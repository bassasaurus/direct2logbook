const test = require('node:test');
const assert = require('node:assert/strict');
const {watermark, payload, ignored, drawDistanceLabels} = require('../../../static/js/leaflet/map_share.js');

test('watermark is drawn in output pixels at bottom left, without quotation marks', () => {
  const calls = [];
  const context = {
    save() { calls.push(['save']); }, restore() { calls.push(['restore']); },
    setTransform(...args) { calls.push(['transform', ...args]); },
    measureText() { return {width: 300}; },
    fillRect(...args) { calls.push(['rectangle', ...args]); },
    fillText(...args) { calls.push(['text', ...args]); this.drawAlpha = this.globalAlpha; },
  };
  const canvas = {width: 2000, height: 1000, getContext: () => context};
  assert.equal(watermark(canvas, 2), canvas);
  assert.deepEqual(calls[1], ['transform', 1, 0, 0, 1, 0, 0]);
  assert.deepEqual(calls.find(row => row[0] === 'text'), ['text', 'www.direct2logbook.com', 16, 984]);
  assert.equal(context.textAlign, 'left');
  assert.equal(context.drawAlpha, 0.5);
  assert.equal(context.font, '500 44px sans-serif');
  assert.equal(calls.some(row => row[0] === 'rectangle'), false);
  assert.equal(calls.at(-1)[0], 'restore');
});

test('sharing contains only the image and public website, never a private logbook URL', () => {
  const file = {name: 'Direct2Logbook-Map.png'};
  assert.deepEqual(payload(file), {
    files: [file], title: 'Direct2Logbook Map', text: 'https://www.direct2logbook.com',
  });
  assert.equal(Object.hasOwn(payload(file), 'url'), false);
});

test('capture omits share/zoom controls and popups while retaining attribution and airport labels', () => {
  const element = (...classes) => ({classList: {contains: value => classes.includes(value)}});
  assert.equal(ignored(element('leaflet-control', 'map-share-control')), true);
  assert.equal(ignored(element('leaflet-control', 'leaflet-control-zoom')), true);
  assert.equal(ignored(element('leaflet-popup-pane')), true);
  assert.equal(ignored(element('leaflet-control', 'leaflet-control-attribution')), false);
  assert.equal(ignored(element('airport-marker-content')), false);
});

const {snapshotView, captureMap} = require('../../../static/js/leaflet/map_share.js');
function mapCapture(width, height, zoom, fail=false) {
  let prefix, setView, removed=false, hostRemoved=false, rendered;
  const host = {style:{}, setAttribute() {}, remove() {hostRemoved=true;}};
  class TileLayer {}
  const handlers = {};
  const environment = {innerWidth:1800, innerHeight:1000,
    document: {createElement:()=>host, body:{appendChild() {}}},
    requestAnimationFrame(fn) {fn();},
    L: {TileLayer, map:()=>({
      attributionControl: {setPrefix(value) {prefix=value;}},
      setView(...args) {setView=args;}, remove() {removed=true;}}),
      tileLayer:()=>({on(name, fn) {handlers[name]=fn;}, addTo() {handlers.load();}})},
  };
  const layer = new TileLayer();layer._url='https://tiles.invalid/{z}/{x}/{y}.png';layer.options={};
  const map = {getSize:()=>({x:width,y:height}), getCenter:()=>({lat:31,lng:-92}), getZoom:()=>zoom,
    getMinZoom:()=>1,getMaxZoom:()=>18,eachLayer(fn) {fn(layer);}};
  return {map, environment, host, get prefix() {return prefix;},
    capture:async(_host,options)=>{rendered=options;if(fail)throw Error('capture failed');return {width:options.width*options.scale,height:options.height*options.scale};},
    get view() {return setView;},get rendered() {return rendered;},get removed() {return removed;},get hostRemoved() {return hostRemoved;}};
}

test('export preserves the actual map viewport, center, fractional zoom and aspect ratio', async()=>{
  for(const [width,height,zoom] of [[1000,500,4.5],[420,700,6.25],[2000,550,3.75]]) {
    const s=mapCapture(width,height,zoom);
    const image=await captureMap(s.map,s.capture,{environment:s.environment});
    assert.equal(s.prefix,false);
    assert.equal(s.host.style.width,width+'px');assert.equal(s.host.style.height,height+'px');
    assert.deepEqual(s.view,[{lat:31,lng:-92},zoom,{animate:false}]);
    assert.equal(s.rendered.width,width);assert.equal(s.rendered.height,height);
    assert.equal(s.rendered.windowWidth,1800);
    assert.equal(image.width/image.height,width/height);
    assert.equal(image.width/width,image.height/height);
    assert.equal(s.removed,true);assert.equal(s.hostRemoved,true);
  }
});
test('capture keeps the view chosen before opening the modal and loading the renderer',async()=>{
  const s=mapCapture(1000,500,4.5);
  const view=snapshotView(s.map,s.environment);
  s.map.getSize=()=>({x:1100,y:550});s.map.getZoom=()=>7;s.map.getCenter=()=>({lat:0,lng:0});
  await captureMap(s.map,s.capture,{environment:s.environment,view});
  assert.equal(s.rendered.width,1000);assert.equal(s.rendered.height,500);
  assert.equal(s.view[1],4.5);assert.deepEqual(s.view[0],{lat:31,lng:-92});
});
test('failed exports clean up the temporary map and host',async()=>{
  const s=mapCapture(1000,500,4.5,true);
  await assert.rejects(captureMap(s.map,s.capture,{environment:s.environment}),/capture failed/);
  assert.equal(s.removed,true);assert.equal(s.hostRemoved,true);
});

test('image capture pins readable mileage colors on the clone without changing the live map', async () => {
  const s = mapCapture(1000, 500, 4.5);
  await captureMap(s.map, s.capture, {environment:s.environment});
  const colors = {};
  const clone = {style:{}, querySelectorAll(selector) {
    assert.equal(selector, '.route-leg-distance');
    return [{style:{setProperty(name, value, priority) {colors[name] = {value, priority};}}}];
  }};
  s.rendered.onclone({getElementById:() => clone});
  assert.equal(clone.style.left, '0');
  assert.deepEqual(colors, {
    '--route-label-fill': {value:'#fff', priority:'important'},
    'background-color': {value:'#fff', priority:'important'},
    color: {value:'#212529', priority:'important'},
  });
  assert.equal(s.host.style.color, undefined);
});

test('app icon sits to the left of the watermark text at the same subtle opacity', () => {
  const calls = [], icon = {};
  const context = {save() {}, restore() {}, setTransform() {}, measureText:()=>({width:210}),
    drawImage(...args) {calls.push({kind:'icon',args,alpha:this.globalAlpha});},
    fillText(...args) {calls.push({kind:'text',args,alpha:this.globalAlpha});}};
  watermark({width:1000,height:400,getContext:()=>context},1,icon);
  assert.deepEqual(calls[0],{kind:'icon',args:[icon,8,328,64,64],alpha:0.5});
  assert.deepEqual(calls[1],{kind:'text',args:['www.direct2logbook.com',84,392],alpha:0.5});
  assert.equal(context.font,'500 22px sans-serif');
});

const {captureGlobe} = require('../../../static/js/leaflet/map_share.js');
function globeCapture(fail) {
  const nodes = [];
  const environment = {document: {body: {appendChild() {}}, createElement(kind) {
    const node = {kind, getContext: () => labelContext(), style: {setProperty(name, value) { this[name] = value; }}, children: [], setAttribute() {}, appendChild(child) {this.children.push(child);},
      remove() {this.removed = true;}};
    if (kind === 'img') Object.defineProperty(node, 'src', {set(value) {this.imageSource = value; queueMicrotask(() => this.onload());}});
    nodes.push(node); return node;
  }}};
  const view = {width: 1000, height: 420, scale: 1.6, dark: true, image: 'data:image/png;base64,frozen-view',
    attribution: 'OpenFreeMap © OpenMapTiles © OpenStreetMap contributors'};
  let rendered;
  return {nodes, environment, view, get rendered() {return rendered;},
    capture: async(host, options) => {rendered = options; if (fail) throw Error('capture failed'); return host;}};
}
test('globe export uses a frozen viewport image and attribution without sharing controls', async () => {
  const s = globeCapture();
  const host = await captureGlobe(s.view, s.capture, {environment: s.environment});
  assert.equal(s.nodes[1].imageSource, s.view.image);
  assert.equal(s.nodes[2].textContent, s.view.attribution);
  assert.equal(host.children.length, 2);
  assert.equal(s.rendered.width, 1000); assert.equal(s.rendered.height, 420); assert.equal(s.rendered.scale, 1.6);
  assert.equal(s.rendered.backgroundColor, '#101923');
  assert.equal(host.removed, true);
});
test('failed globe exports remove their temporary image container', async () => {
  const s = globeCapture(true);
  await assert.rejects(captureGlobe(s.view, s.capture, {environment: s.environment}), /capture failed/);
  assert.equal(s.nodes[0].removed, true);
});
test('dark globe exports use a readable watermark', () => {
  const context = {save() {}, restore() {}, setTransform() {}, measureText: () => ({width: 200}), fillText() {}};
  watermark({width: 1000, height: 420, getContext: () => context}, 1, null, true);
  assert.equal(context.fillStyle, '#edf1f7');
});

const {dateHeading} = require('../../../static/js/leaflet/map_share.js');
test('shared-image date range is placed at top left with readable theme colors', () => {
  for (const text of ['January – December 2026', 'March, 2018', 'June 4th, 2011']) {
    let drawn;
    const context = {save() {}, restore() {}, setTransform() {}, measureText: () => ({width: 250}),
      fillText(...args) {drawn = args;}};
    dateHeading({width: 1200, getContext: () => context}, text, 2, true);
    assert.deepEqual(drawn, [text, 16, 16]);
    assert.equal(context.textBaseline, 'top'); assert.equal(context.fillStyle, '#edf1f7');
  }
});

test('selected distance and unit are drawn in the top-right corner', () => {
  let drawn;
  const context = {save() {}, restore() {}, setTransform() {}, measureText: () => ({width: 180}), fillText(...args) {drawn = args;}};
  dateHeading({width: 1200, getContext: () => context}, '202,125.2 NM', 1, false, 'right', 500);
  assert.equal(context.textAlign, 'right'); assert.deepEqual(drawn, ['202,125.2 NM', 1192, 8]);
});

test('globe export preserves pointed labels from the frozen view in both themes', async () => {
  for (const dark of [false, true]) {
    const s = globeCapture(); s.view.dark = dark;
    s.view.labels = [{text: '125 NM', x: 300, y: 200, angle: -30, direction: 'left'}];
    const host = await captureGlobe(s.view, s.capture, {environment:s.environment});
    const label = host.children[2];
    assert.match(label.className, /route-leg-distance--left/);
    assert.equal(label.textContent, '125 NM');
    assert.equal(label.style.left, '300px');
    assert.equal(label.style.top, '200px');
    assert.equal(label.style.transform, 'translate(-50%, -50%) rotate(-30deg)');
    assert.equal(label.style['--route-label-fill'], dark ? '#191f29' : '#fff');
    assert.equal(label.style.color, dark ? '#edf1f7' : '#212529');
  }
});

test('watermark logo, text, and edge spacing scale together with exported image width', () => {
  for (const width of [400, 800, 1600]) {
    const scale = width / 1000, icon = {}, calls = [];
    const context = {save() {}, restore() {}, setTransform() {}, measureText:()=>({width:100}),
      drawImage(...args) { calls.push(args); }, fillText(...args) { calls.push(args); }};
    // Changing capture DPI alone must not change proportions within the same output.
    watermark({width,height:width/2,getContext:()=>context},3,icon);
    assert.equal(context.font, `500 ${22 * scale}px sans-serif`);
    assert.equal(calls[0][0], icon);
    [8 * scale, width/2 - 72 * scale, 64 * scale, 64 * scale].forEach((value, i) =>
      assert.ok(Math.abs(calls[0][i + 1] - value) < 1e-9));
    assert.equal(calls[1][0], 'www.direct2logbook.com');
    assert.ok(Math.abs(calls[1][1] - 84 * scale) < 1e-9);
    assert.ok(Math.abs(calls[1][2] - (width/2 - 8 * scale)) < 1e-9);
    assert.equal(context.globalAlpha, .5);
  }
});

function labelContext() {
  const calls = [];
  const context = {calls, measureText: () => ({width: 40})};
  for (const name of ['save','restore','setTransform','translate','rotate','beginPath','moveTo','lineTo','closePath','fill','stroke','fillText']) {
    context[name] = (...args) => calls.push({name, args, stroke: context.strokeStyle, fill: context.fillStyle});
  }
  return context;
}

test('export paints outlines around the full distance silhouette in both themes and at capture scale', () => {
  for (const dark of [false, true]) for (const direction of ['left', 'right', 'both']) {
    const context = labelContext(), canvas = {getContext: () => context};
    assert.equal(drawDistanceLabels(canvas, [{text:'125 NM', x:100, y:80, angle:30, direction}], 2, dark), canvas);
    assert.deepEqual(context.calls.find(c => c.name === 'setTransform').args, [2,0,0,2,0,0]);
    assert.deepEqual(context.calls.find(c => c.name === 'translate').args, [100,80]);
    assert.equal(context.calls.find(c => c.name === 'stroke').stroke, dark ? '#fff' : '#000');
    assert.equal(context.calls.find(c => c.name === 'fill').fill, dark ? '#191f29' : '#fff');
    const tips = context.calls.filter(c => c.name === 'lineTo' && c.args[1] === 0);
    assert.equal(tips.length, direction === 'both' ? 2 : 1);
    assert.equal(tips.some(c => c.args[0] < 0), direction !== 'right');
    assert.equal(tips.some(c => c.args[0] > 0), direction !== 'left');
    assert.deepEqual(context.calls.find(c => c.name === 'fillText').args, ['125 NM',0,0]);
  }
});

test('flat-map export captures label positions and paints the outline after rendering the map', async () => {
  const s = mapCapture(1000,500,4.5), context = labelContext();
  const label = {textContent:'125 NM', offsetWidth:48, offsetHeight:18,
    getBoundingClientRect: () => ({left:-19900, top:71, width:48, height:18}),
    classList:{contains: name => name === 'route-leg-distance--left'}};
  s.host.getBoundingClientRect = () => ({left:-20000,top:0});
  s.host.querySelectorAll = () => [label];
  s.environment.getComputedStyle = () => ({transform:'matrix(1, 0, 0, 1, 0, 0)',font:'600 12px Arial'});
  const canvas = {getContext: () => context};
  await captureMap(s.map, async (host, options) => {
    const style = {setProperty() {}};
    options.onclone({getElementById: () => ({style:{},querySelectorAll: () => [{style}]})});
    assert.equal(style.visibility,'hidden');
    return canvas;
  }, {environment:s.environment});
  assert.deepEqual(context.calls.find(c => c.name === 'translate').args,[124,80]);
  assert.equal(context.calls.find(c => c.name === 'stroke').stroke,'#000');
  assert.equal(s.hostRemoved,true);
});

test('export doubles the previous desktop ceiling while bounding report memory', () => {
  const {exportScale} = require('../../../static/js/leaflet/map_share.js');
  assert.equal(exportScale(1200, 600) * 1200, 3200);
  assert.equal(exportScale(400, 700), 4);
  for (const [w, h] of [[3000, 3000], [3840, 2160], [450, 900]]) {
    const scale = exportScale(w, h);
    assert.ok(w * (h + w * .464) * scale * scale <= 11000000);
  }
});

test('report respects the selected units and missing distances', () => {
  const {distance} = require('../../../static/js/leaflet/map_report.js');
  assert.deepEqual(distance(1000, 'km'), ['1,852.0', 'km']);
  assert.deepEqual(distance(1000, 'mi'), ['1,150.8', 'mi']);
  assert.deepEqual(distance(null, 'nm'), ['—', 'NM']);
});
