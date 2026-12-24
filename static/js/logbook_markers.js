(function () {
  'use strict';
  var panel = document.getElementById('logbook-markers');
  if (!panel) return;
  var form = panel.closest('form'), field = form.querySelector('[name="markers"]');
  var aircraft = [], flights = [], loaded = false, loading = null, labels = {}, excluded = new Set();
  var status = document.getElementById('marker-status');
  var checks = document.getElementById('marker-checkrides'), rules = document.getElementById('marker-rules');
  var results = document.getElementById('marker-preview-results'), searchGeneration = 0, previewGeneration = 0;
  var certificateOptions = [['private','Private'],['instrument','Instrument'],['commercial','Commercial'],['multi_engine','Multi Engine'],['cfi','CFI']];
  var certificateControls = [];
  var metrics = [['total_time','Total Time'],['pilot_in_command','PIC'],['second_in_command','SIC'],['cross_country','Cross-Country'],['night','Night'],['instrument','Actual Instrument'],['simulated_instrument','Simulated Instrument'],['dual','Dual Received'],['instructor','Instructor'],['solo','Solo']];

  function element(tag, text, className) {
    var node = document.createElement(tag);
    if (text) node.textContent = text;
    if (className) node.className = className;
    return node;
  }
  function input(label, type, value, placeholder) {
    var wrap = element('label', '', 'd-block small mb-2'); wrap.appendChild(element('span',label,'d-block mb-1'));
    var control = element('input', '', 'form-control'); control.type = type; control.value = value || '';
    if (placeholder) control.placeholder = placeholder;
    if (type === 'number') { control.min = '.1'; control.step = '.1'; control.max = '9999999'; }
    wrap.appendChild(control); return {wrap:wrap, control:control};
  }
  function select(label, options, value) {
    var wrap = element('label', '', 'd-block small mb-2'); wrap.appendChild(element('span',label,'d-block mb-1'));
    var control = element('select', '', 'form-select');
    options.forEach(function (item) { var option = element('option',item[1]); option.value = item[0]; control.appendChild(option); });
    control.value = value === undefined || value === null ? '' : String(value);
    wrap.appendChild(control); return {wrap:wrap, control:control};
  }
  function aircraftChoices() { return [['','All Aircraft']].concat(aircraft.map(function (a) { return [a.id,a.aircraft_type]; })); }
  function flightChoices() { return [['','Choose a Flight']].concat(flights.map(function (f) { return [f.id,f.label]; })); }
  function addRow(parent, fields) {
    var row = element('div','','border rounded p-2 mb-2'), grid = element('div','','row g-2');
    fields.forEach(function (field) { var col = element('div','','col-12 col-sm-6'); col.appendChild(field.wrap); grid.appendChild(col); });
    row.appendChild(grid);
    var remove = element('button','Remove','btn btn-outline-danger btn-sm'); remove.type = 'button';
    remove.addEventListener('click',function () { row.remove(); changed(); });
    row.markerActions = element('div','','d-flex align-items-center gap-2');
    row.markerActions.appendChild(remove); row.appendChild(row.markerActions); parent.appendChild(row); return row;
  }
  function addCheckride(item) {
    item = item || {};
    var flight = select('Flight',flightChoices(),item.flight_id);
    var category = item.category || 'other_failed';
    var label = input('Marker Label','text',item.label,'Failed FAA Checkride'); label.control.maxLength = 70;
    var row = addRow(checks,[flight,label]); row.read = function () { return {flight_id:Number(flight.control.value),category:category,label:label.control.value}; };
    flight.control.dataset.markerFlight = '1';
    attachPreview(row, function () { return label.control.value.trim() || 'Failed FAA Checkride'; });
  }
  function attachPreview(row, readLabel) {
    var preview = window.createLogbookMarkerPreview({inline:!!row.markerActions});
    (row.markerActions || row).appendChild(preview.node);
    function update() { preview.update(readLabel()); }
    row.addEventListener('input', update);
    row.addEventListener('change', update);
    update();
  }
  function addRule(item) {
    item = item || {};
    var hours = input('Hours','number',item.hours,'1000');
    var metric = select('Time Measure',metrics,item.metric || 'total_time');
    var engine = select('Engine',[['','All Engines'],['turbine','Turbine'],['piston','Piston'],['electric','Electric']],item.engine);
    var air = select('Aircraft',aircraftChoices(),item.aircraft_id);
    var role = select('Command Role / Condition',[['','Any']].concat(metrics.filter(function (m) { return ['pilot_in_command','second_in_command','cross_country','dual','instructor','solo'].includes(m[0]); })),item.role);
    var label = input('Marker Label (Optional)','text',item.label); label.control.maxLength = 70;
    function roleAvailability() {
      role.control.disabled = metric.control.value !== 'total_time';
      if (role.control.disabled) role.control.value = '';
    }
    metric.control.addEventListener('change',roleAvailability); roleAvailability();
    var row = addRow(rules,[hours,metric,engine,air,role,label]);
    row.read = function () { return {hours:hours.control.value,metric:metric.control.value,engine:engine.control.value,aircraft_id:air.control.value ? Number(air.control.value) : null,role:role.control.value,label:label.control.value}; };
    attachPreview(row, function () {
      if (label.control.value.trim()) return label.control.value;
      var value = Number(hours.control.value);
      var parts = [hours.control.value && Number.isFinite(value) ? value.toLocaleString('en-US', {minimumFractionDigits:1,maximumFractionDigits:1})+' hr' : 'Hours'];
      if (engine.control.value) parts.push(engine.control.options[engine.control.selectedIndex].textContent);
      parts.push(metrics.find(function (item) { return item[0] === (role.control.value || metric.control.value); })[1]);
      if (air.control.value) parts.push(aircraft.find(function (item) { return String(item.id) === air.control.value; }).aircraft_type);
      return parts.join(' ');
    });
  }
  function config() {
    if (!document.getElementById('markers-enabled').checked) return {};
    var milestones = document.getElementById('marker-total-hours').value.split(';').map(function (v) { return v.trim().replace(/,/g,''); }).filter(Boolean).map(function (hours) { return {hours:hours,metric:'total_time',engine:'',role:'',aircraft_id:null,label:''}; });
    milestones = milestones.concat(Array.from(rules.children).map(function (row) { return row.read(); }));
    return {enabled:true,primary:true,certificates:certificateControls.filter(function (item) { return item.checkbox.checked; }).map(function (item) { return {certificate:item.name,flight_id:Number(item.flight.value)}; }),failed:document.getElementById('markers-failed').checked,
      checkrides:Array.from(checks.children).map(function (row) { return row.read(); }),rules:milestones,
      first_aircraft:Array.from(document.querySelectorAll('[data-marker-aircraft]:checked')).map(function (node) { return Number(node.value); }),
      labels:labels,excluded:Array.from(excluded)};
  }
  function changed() { previewGeneration++; results.replaceChildren(); status.textContent = 'Preview Markers to Review Your Changes.'; }
  function apply(data) {
    var saved = data.preferences || {}; aircraft = data.aircraft; flights = data.flights;
    labels = saved.labels || {}; excluded = new Set(saved.excluded || []);
    document.getElementById('markers-enabled').checked = !!saved.enabled;
    document.getElementById('marker-options').hidden = !saved.enabled;
    if (saved.enabled) panel.open = true;
    document.getElementById('markers-failed').checked = saved.failed !== false;
    var certificateList = document.getElementById('marker-certificates');
    certificateOptions.forEach(function (option) {
      var selected = (saved.certificates || []).find(function (item) { return item.certificate === option[0]; });
      var row = element('div','','mb-2'), label = element('label','','form-check mb-1');
      var box = element('input','','form-check-input'); box.type='checkbox'; box.checked=!!selected;
      label.appendChild(box); label.appendChild(element('span',option[1],'form-check-label'));
      var savedFlight = selected && flights.find(function (f) { return f.id === selected.flight_id; });
      var day = input(option[1]+' Date','text',savedFlight && savedFlight.date,'Select Date');
      day.control.dataset.dateNotFuture = 'true';
      day.control.id = 'marker-'+option[0]+'-date';
      day.control.setAttribute('aria-label',option[1]+' Date');
      var flight = select(option[1]+' Flight',flightChoices(),selected && selected.flight_id);
      flight.control.dataset.markerFlight = '1'; flight.control.dataset.certificateFlight = '1';
      var fields = element('div','','row g-2');
      [day,flight].forEach(function (field) { var col=element('div','','col-12 col-sm-6'); col.appendChild(field.wrap); fields.appendChild(col); });
      var message=element('p','','small text-muted mb-2'); message.setAttribute('role','status');
      function showFlight() {
        fields.hidden=!box.checked; message.hidden=!box.checked;
        fields.style.setProperty('display',box.checked ? 'flex' : 'none','important');
      }
      var dateGeneration=0;
      function setFlightOptions(options, choice) {
        flight.control.replaceChildren();
        [['','Choose a Flight']].concat(options.map(function (f) { return [f.id,f.label]; })).forEach(function (item) {
          var optionNode=element('option',item[1]); optionNode.value=item[0]; flight.control.appendChild(optionNode);
        });
        flight.control.value=choice ? String(choice) : '';
      }
      day.control.addEventListener('change',async function () {
        var generation=++dateGeneration, value=day.control.value.trim();
        changed(); setFlightOptions([],null);
        if (!value) { flight.control.disabled=false; setFlightOptions(flights,null); message.textContent=''; return; }
        flight.control.disabled=true; message.textContent='Loading Flights';
        try {
          var response=await fetch(panel.dataset.choicesUrl+'?date='+encodeURIComponent(value),{credentials:'same-origin',cache:'no-store'});
          var data=await response.json(); if (generation!==dateGeneration) return;
          if (!response.ok) throw Error(data.message || 'Unable to Load Flights. Please Try Again.');
          data.flights.forEach(function (f) { if (!flights.some(function (existing) { return existing.id===f.id; })) flights.push(f); });
          setFlightOptions(data.flights,data.flights.length===1 ? data.flights[0].id : null);
          message.textContent=data.flights.length===0 ? 'No Flights on This Date.' : data.flights.length===1 ? 'Flight Selected.' : data.flights.length+' Flights on This Date. Choose One.';
        } catch (error) { if (generation===dateGeneration) message.textContent=error.message; }
        finally { if (generation===dateGeneration) flight.control.disabled=false; }
      });
      flight.control.addEventListener('change',function () {
        var selectedFlight=flights.find(function (f) { return String(f.id)===flight.control.value; });
        if (selectedFlight) {
          if (day.control._flatpickr) day.control._flatpickr.setDate(selectedFlight.date,false,'Y-m-d');
          else day.control.value=selectedFlight.date;
        }
      });
      showFlight(); box.addEventListener('change',showFlight);
      row.appendChild(label); row.appendChild(fields); row.appendChild(message); certificateList.appendChild(row);
      if (window.setupEndorsementCalendar) {
        window.setupEndorsementCalendar(day.control,{static:true});
        var wrapper=day.control.closest('.flatpickr-wrapper');
        if (wrapper) wrapper.style.display='block';
      }
      certificateControls.push({name:option[0],checkbox:box,flight:flight.control,date:day.control,refresh:function (options) { setFlightOptions(options,flight.control.value); }});
    });
    (saved.checkrides || []).forEach(addCheckride);
    var totals = [];
    (saved.rules || []).forEach(function (rule) {
      if (rule.metric === 'total_time' && !rule.engine && !rule.role && !rule.aircraft_id && !rule.label) totals.push(rule.hours);
      else addRule(rule);
    });
    document.getElementById('marker-total-hours').value = totals.join('; ');
    var list = document.getElementById('marker-aircraft');
    aircraft.forEach(function (a) {
      var col = element('div','','col'), label = element('label','','form-check');
      var box = element('input','','form-check-input'); box.type='checkbox'; box.value=a.id; box.dataset.markerAircraft='1'; box.checked=(saved.first_aircraft || []).includes(a.id);
      label.appendChild(box); label.appendChild(element('span',a.aircraft_type,'form-check-label')); col.appendChild(label); list.appendChild(col);
    });
  }
  async function load() {
    if (loaded) return;
    if (loading) return loading;
    loading = (async function () {
      var response = await fetch(panel.dataset.choicesUrl,{credentials:'same-origin',cache:'no-store'});
      if (!response.ok) throw Error('Unable to Load Marker Options. Please Try Again.');
      apply(await response.json()); loaded = true;
    })();
    try { await loading; } finally { loading = null; }
  }
  document.getElementById('pdf-export-modal').addEventListener('shown.bs.modal',function () {
    load().catch(function (error) { panel.open=true; status.textContent=error.message; document.getElementById('marker-options').hidden=false; });
  });
  panel.addEventListener('toggle',function () { if (panel.open) load().catch(function (error) { status.textContent=error.message; document.getElementById('marker-options').hidden=false; }); });
  document.getElementById('markers-enabled').addEventListener('change',function (event) { document.getElementById('marker-options').hidden=!event.target.checked; });
  panel.addEventListener('change',function (event) { if (!event.target.closest('#marker-preview-results')) changed(); });
  document.getElementById('marker-add-checkride').addEventListener('click',function () { addCheckride(); changed(); });
  document.getElementById('marker-add-rule').addEventListener('click',function () { addRule(); changed(); });
  document.getElementById('marker-flight-search').addEventListener('keydown',function (event) {
    if (event.key === 'Enter') { event.preventDefault(); document.getElementById('marker-search').click(); }
  });
  document.getElementById('marker-search').addEventListener('click',async function () {
    var generation = ++searchGeneration;
    try {
      var response = await fetch(panel.dataset.choicesUrl+'?q='+encodeURIComponent(document.getElementById('marker-flight-search').value),{credentials:'same-origin',cache:'no-store'});
      if (!response.ok) throw Error('Unable to Search Flights. Please Try Again.');
      var data = await response.json(); if (generation !== searchGeneration) return;
      var existing = new Map(flights.map(function (flight) { return [flight.id,flight]; }));
      data.flights.forEach(function (flight) { existing.set(flight.id,flight); }); flights=Array.from(existing.values());
      document.querySelectorAll('[data-marker-flight]:not([data-certificate-flight])').forEach(function (control) {
        var selected=control.value; control.replaceChildren(); flightChoices().forEach(function (item) { var option=element('option',item[1]); option.value=item[0]; control.appendChild(option); }); control.value=selected;
      });
      certificateControls.forEach(function (item) { if (!item.date.value.trim()) item.refresh(flights); });
      status.textContent=data.flights.length+' Flights Found. Choose One for Your Marker.';
    } catch (error) { status.textContent=error.message; }
  });
  document.getElementById('marker-preview').addEventListener('click',async function () {
    var generation=++previewGeneration; status.textContent='Updating';
    try {
      var body = new FormData(); body.set('markers',JSON.stringify(config())); body.set('csrfmiddlewaretoken',form.querySelector('[name="csrfmiddlewaretoken"]').value);
      var response = await fetch(panel.dataset.previewUrl,{method:'POST',body:body,credentials:'same-origin'});
      var data = await response.json(); if (generation !== previewGeneration) return;
      if (!response.ok) throw Error(data.message || 'Unable to Preview Markers. Please Try Again.');
      results.replaceChildren();
      data.warnings.forEach(function (message) { results.appendChild(element('p',message,'small text-warning')); });
      data.entries.forEach(function (entry) {
        var row=element('div','','border-top py-2'), line=element('label','','form-check');
        var box=element('input','','form-check-input'); box.type='checkbox'; box.checked=entry.included;
        line.appendChild(box); line.appendChild(element('span',entry.date+' · Flight '+entry.number+' · '+entry.route,'form-check-label small'));
        box.addEventListener('change',function () { if (box.checked) excluded.delete(entry.key); else excluded.add(entry.key); });
        var label=input('Marker Label','text',entry.label); label.control.maxLength=70;
        label.control.addEventListener('input',function () { labels[entry.key]=label.control.value; });
        row.appendChild(line); row.appendChild(label.wrap); results.appendChild(row);
        attachPreview(row, function () { return label.control.value; });
      });
      status.textContent=data.entries.length+' Matching Markers. Choose Which to Include.';
    } catch (error) { if (generation===previewGeneration) status.textContent=error.message; }
  });
  form.prepareLogbookMarkers = function () {
    if (loading && !loaded) { panel.open=true; status.textContent='Loading Marker Preferences. Please Try Again.'; return false; }
    document.getElementById('id_remember_markers').disabled = !loaded;
    field.value=JSON.stringify(config());
    if (document.getElementById('markers-enabled').checked && !loaded) { status.textContent='Wait for Marker Options to Load, Then Try Again.'; return false; }
    return true;
  };
}());
