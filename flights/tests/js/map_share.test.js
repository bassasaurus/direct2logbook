const test = require('node:test');
const assert = require('node:assert/strict');
const {watermark, payload, ignored} = require('../../../static/js/leaflet/map_share.js');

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
  assert.deepEqual(calls.find(row => row[0] === 'text'), ['text', 'www.direct2logbook.com', 44, 920]);
  assert.equal(context.textAlign, 'left');
  assert.equal(context.drawAlpha, 0.5);
  assert.equal(context.font, '500 36px sans-serif');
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
  let setView, removed=false, hostRemoved=false, rendered;
  const host = {style:{}, setAttribute() {}, remove() {hostRemoved=true;}};
  class TileLayer {}
  const handlers = {};
  const environment = {innerWidth:1800, innerHeight:1000,
    document: {createElement:()=>host, body:{appendChild() {}}},
    requestAnimationFrame(fn) {fn();},
    L: {TileLayer, map:()=>({setView(...args) {setView=args;}, remove() {removed=true;}}),
      tileLayer:()=>({on(name, fn) {handlers[name]=fn;}, addTo() {handlers.load();}})},
  };
  const layer = new TileLayer();layer._url='https://tiles.invalid/{z}/{x}/{y}.png';layer.options={};
  const map = {getSize:()=>({x:width,y:height}), getCenter:()=>({lat:31,lng:-92}), getZoom:()=>zoom,
    getMinZoom:()=>1,getMaxZoom:()=>18,eachLayer(fn) {fn(layer);}};
  return {map, environment, host,
    capture:async(_host,options)=>{rendered=options;if(fail)throw Error('capture failed');return {width:options.width*options.scale,height:options.height*options.scale};},
    get view() {return setView;},get rendered() {return rendered;},get removed() {return removed;},get hostRemoved() {return hostRemoved;}};
}

test('export preserves the actual map viewport, center, fractional zoom and aspect ratio', async()=>{
  for(const [width,height,zoom] of [[1000,500,4.5],[420,700,6.25],[2000,550,3.75]]) {
    const s=mapCapture(width,height,zoom);
    const image=await captureMap(s.map,s.capture,{environment:s.environment});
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
  watermark({width:800,height:400,getContext:()=>context},1,icon);
  assert.deepEqual(calls[0],{kind:'icon',args:[icon,22,324,60,60],alpha:0.5});
  assert.deepEqual(calls[1],{kind:'text',args:['www.direct2logbook.com',90,360],alpha:0.5});
  assert.equal(context.font,'500 18px sans-serif');
});
