(function () {
  'use strict';
  window.createLogbookMarkerPreview = function (options) {
    options = options || {};
    var node = document.createElement('div');
    node.className = options.inline ? 'flex-shrink-1 ms-auto' : 'mt-2';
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
    var svg = svgElement('svg', {height:28, role:'img'});
    svg.style.display = 'block';
    svg.style.backgroundColor = '#fff';
    svg.style.maxWidth = '100%';
    var box = svgElement('rect', {x:14, y:1, height:26, fill:'#f3f3f3', stroke:'#555', 'stroke-width':1});
    var pointer = svgElement('polygon', {fill:'#000'});
    var text = svgElement('text', {fill:'#000', 'font-family':'Helvetica, Arial, sans-serif', 'font-size':12, 'font-weight':'bold', 'text-anchor':'middle'});
    svg.appendChild(box); svg.appendChild(pointer); svg.appendChild(text); node.appendChild(svg);
    function update(value) {
      var label = String(value || '').trim().replace(/\s+/g, ' ') || 'Marker';
      text.textContent = label;
      // Measure the same font used by the preview; retain a safe fallback for hidden dialogs.
      var length = typeof text.getComputedTextLength === 'function' ? text.getComputedTextLength() : 0;
      var width = Math.ceil((length || label.length * 7.5) + 18);
      svg.setAttribute('width', width + 22);
      svg.setAttribute('viewBox', '0 0 ' + (width + 22) + ' 28');
      svg.setAttribute('aria-label', 'Marker preview: ' + label);
      box.setAttribute('width', width);
      pointer.setAttribute('points', '15,8 5,14 15,20');
      text.setAttribute('x', 14 + width/2);
      text.setAttribute('y', 18);
    }
    return {node:node, update:update};
  };
}());
