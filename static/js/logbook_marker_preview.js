(function () {
  'use strict';
  window.createLogbookMarkerPreview = function (options) {
    options = options || {};
    var node = document.createElement('div');
    node.className = options.inline ? 'flex-shrink-0' : 'mt-2';
    node.style.minWidth = '0';
    var caption = document.createElement('div');
    caption.className = options.inline ? 'visually-hidden' : 'small text-muted mb-1';
    caption.textContent = 'Marker Preview';
    node.appendChild(caption);
    function svgElement(tag, attributes) {
      var result = document.createElementNS('http://www.w3.org/2000/svg', tag);
      Object.keys(attributes).forEach(function (key) { result.setAttribute(key, attributes[key]); });
      return result;
    }
    var svg = svgElement('svg', {width:40, role:'img'});
    svg.style.display = 'block';
    svg.style.maxWidth = '100%';
    var box = svgElement('rect', {x:14, y:1, width:18, fill:'var(--bs-tertiary-bg, #f3f3f3)', stroke:'var(--bs-border-color, #555)', 'stroke-width':1});
    var pointer = svgElement('polygon', {fill:'var(--bs-body-color, #212529)'});
    var text = svgElement('text', {fill:'var(--bs-body-color, #212529)', 'font-family':'Helvetica, Arial, sans-serif', 'font-size':12, 'font-weight':'bold', 'text-anchor':'middle'});
    svg.appendChild(box); svg.appendChild(pointer); svg.appendChild(text); node.appendChild(svg);
    function update(value) {
      var label = String(value || '').trim().replace(/\s+/g, ' ') || 'Marker';
      text.textContent = label;
      // Measure the same font used by the preview; retain a safe fallback for hidden dialogs.
      var length = typeof text.getComputedTextLength === 'function' ? text.getComputedTextLength() : 0;
      var height = Math.ceil((length || label.length * 7.5) + 18);
      svg.setAttribute('height', height + 2);
      svg.setAttribute('viewBox', '0 0 40 ' + (height + 2));
      svg.setAttribute('aria-label', 'Marker preview: ' + label);
      box.setAttribute('height', height);
      pointer.setAttribute('points', '15,'+(height/2-6)+' 5,'+(height/2)+' 15,'+(height/2+6));
      text.setAttribute('transform', 'translate(19,'+(height/2+1)+') rotate(90)');
    }
    return {node:node, update:update};
  };
}());
