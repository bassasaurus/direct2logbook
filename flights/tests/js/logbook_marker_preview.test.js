const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

function preview(options) {
  function element(tag) {
    return {tag, children:[], attributes:{}, style:{}, textContent:'',
      appendChild(child) {this.children.push(child);},
      setAttribute(name, value) {this.attributes[name] = value;}};
  }
  const window = {};
  vm.runInNewContext(fs.readFileSync(require.resolve('../../../static/js/logbook_marker_preview.js'), 'utf8'), {
    window, document:{createElement:element, createElementNS:(_, tag) => element(tag)}
  });
  return window.createLogbookMarkerPreview(options);
}

test('marker preview is horizontal, grayscale, and has an attached filled triangle', () => {
  const p = preview(); p.update('1,000.0 hr Turbine PIC');
  const svg = p.node.children[1], [box, pointer, text] = svg.children;
  assert.equal(text.textContent, '1,000.0 hr Turbine PIC');
  assert.equal(text.attributes.transform, undefined);
  assert.equal(svg.attributes.height, 28);
  assert.ok(svg.attributes.width > svg.attributes.height);
  assert.equal(box.attributes.fill, '#f3f3f3');
  assert.equal(svg.style.backgroundColor, '#fff');
  assert.equal(pointer.tag, 'polygon'); assert.equal(pointer.attributes.fill, '#000');
  assert.equal(svg.attributes['aria-label'], 'Marker preview: 1,000.0 hr Turbine PIC');
});

test('editing a label resizes the preview without interpreting user text as HTML', () => {
  const p = preview(); p.update('Private');
  const svg = p.node.children[1], initialWidth = svg.attributes.width;
  p.update('  <img src=x>  Long\n Custom Label  ');
  assert.equal(svg.children[2].textContent, '<img src=x> Long Custom Label');
  assert.ok(svg.attributes.width > initialWidth);
  assert.equal(svg.children.length, 3);
  p.update(''); assert.equal(svg.children[2].textContent, 'Marker');
});

 test('inline preview leaves room beside Remove and keeps its caption accessible', () => {
  const p = preview({inline:true}); p.update('1,000 hr PIC');
  assert.equal(p.node.className, 'flex-shrink-1 ms-auto');
  assert.equal(p.node.style.minWidth, '0');
  assert.equal(p.node.children[0].className, 'visually-hidden');
  assert.equal(p.node.children[0].textContent, 'Marker Preview');
});
