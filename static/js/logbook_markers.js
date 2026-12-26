(function () {
  'use strict';
  var panel = document.getElementById('logbook-markers');
  if (!panel) return;
  var form = panel.closest('form'), field = form.querySelector('[name="markers"]');
  var aircraft = [], flights = [], loaded = false, loading = null, labels = {}, excluded = new Set();
  var status = document.getElementById('marker-status');
  var checks = document.getElementById('marker-checkrides'), rules = document.getElementById('marker-rules');
  var previewGeneration = 0, previewTimer, previewTargets = [];
  var certificateOptions = [['private','Private'],['instrument','Instrument'],['commercial','Commercial'],['multi_engine','Multi Engine'],['cfi','CFI']];
  var certificateControls = [], customMarkerNumber=0, includeLegacyFailed=true;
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
    var category = item.category || 'custom';
    var day=input('Date','text','','Select Date');
    day.control.dataset.dateNotFuture='true'; day.control.id='marker-custom-date-'+(++customMarkerNumber);
    day.control.setAttribute('aria-label','Marker Date');
    var label = input('Marker Label','text',item.label,'Custom Marker'); label.control.maxLength = 70;
    var row = addRow(checks,[day,flight,label]); row.read = function () { return {flight_id:Number(flight.control.value),category:category,label:label.control.value.trim() || 'Custom Marker'}; };
    flight.control.dataset.markerFlight = '1';
    attachPreview(row, function () { return (label.control.value.trim() || 'Custom Marker')+(category.endsWith('_failed') ? ' — Failed' : ''); }, function (entry) { return entry.key==='checkride:'+flight.control.value; });
    var message=element('p','','small text-muted mb-1'); row.markerActions.before(message);
    var selectedFlight=flights.find(function (f) { return f.id===item.flight_id; });
    if (window.setupEndorsementCalendar) {
      window.setupEndorsementCalendar(day.control,{static:true});
      var wrapper=day.control.closest('.flatpickr-wrapper'); if (wrapper) wrapper.style.display='block';
    }
    if (selectedFlight) {
      if (day.control._flatpickr) day.control._flatpickr.setDate(selectedFlight.date,false,'Y-m-d');
      else day.control.value=selectedFlight.date;
    }
    var dateGeneration=0;
    day.control.addEventListener('change',async function () {
      var generation=++dateGeneration, value=day.control.value.trim();
      flight.control.replaceChildren();
      function options(rows) {
        flight.control.replaceChildren();
        [['','Choose a Flight']].concat(rows.map(function (f) { return [f.id,f.label]; })).forEach(function (item) { var option=element('option',item[1]); option.value=item[0]; flight.control.appendChild(option); });
        if (rows.length===1) flight.control.value=String(rows[0].id);
      }
      if (!value) { options(flights); message.textContent=''; changed(); return; }
      flight.control.disabled=true; message.textContent='Loading Flights'; changed();
      try {
        var response=await fetch(panel.dataset.choicesUrl+'?date='+encodeURIComponent(value),{credentials:'same-origin',cache:'no-store'});
        var data=await response.json(); if (generation!==dateGeneration) return;
        if (!response.ok) throw Error(data.message || 'Unable to Load Flights.');
        data.flights.forEach(function (f) { if (!flights.some(function (existing) { return existing.id===f.id; })) flights.push(f); });
        options(data.flights); message.textContent=data.flights.length ? '' : 'No Flights on This Date.'; changed();
      } catch (error) { if (generation===dateGeneration) message.textContent=error.message; }
      finally { if (generation===dateGeneration) flight.control.disabled=false; }
    });
    flight.control.addEventListener('change',function () {
      var selected=flights.find(function (f) { return String(f.id)===flight.control.value; });
      if (selected && day.control._flatpickr) day.control._flatpickr.setDate(selected.date,false,'Y-m-d');
    });
  }
  function attachPreview(row, readLabels, matches) {
    var body = element('div','','flex-grow-1'); body.style.minWidth='0';
    while (row.firstChild) body.appendChild(row.firstChild);
    var previews = element('div','','d-flex flex-wrap justify-content-end gap-1 flex-shrink-0');
    previews.style.maxWidth='40%';
    var matching = element('div','','small text-muted mt-1'); matching.dataset.markerResult='1';
    row.classList.add('d-flex','align-items-center','gap-2');
    body.appendChild(matching); row.appendChild(body); row.appendChild(previews);
    var target = {row:row, entries:[], matches:matches, matching:matching, update:function () {
      var values = readLabels(); if (!Array.isArray(values)) values=values ? [values] : [];
      previews.replaceChildren();
      values.forEach(function (label, index) {
        var preview=window.createLogbookMarkerPreview({inline:true});
        previews.appendChild(preview.node);
        var entry=typeof label==='object' ? target.entries.find(function (item) { return item.rule_index===label.ruleIndex; }) : target.entries[index];
        preview.update(entry ? entry.label : typeof label==='object' ? label.label : label);
      });
    }};
    previewTargets.push(target); target.update(); return target;
  }
  function totalHours() {
    return document.getElementById('marker-total-hours').value.split(';').map(function (v) { return v.trim().replace(/,/g,''); }).filter(Boolean);
  }
  function hoursLabel(value) { return Number(value).toLocaleString('en-US',{minimumFractionDigits:1,maximumFractionDigits:1})+' hr Total Time'; }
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
    }, function (entry, cfg) { return entry.rule_index===cfg.rules.length-rules.children.length+Array.from(rules.children).indexOf(row); });
  }
  function config() {
    if (!document.getElementById('markers-enabled').checked) return {};
    var milestones = totalHours().map(function (hours) { return {hours:hours,metric:'total_time',engine:'',role:'',aircraft_id:null,label:''}; });
    milestones = milestones.concat(Array.from(rules.children).map(function (row) { return row.read(); }));
    return {enabled:true,primary:true,certificates:certificateControls.filter(function (item) { return item.checkbox.checked; }).map(function (item) { return {certificate:item.name,flight_id:Number(item.flight.value)}; }),failed:includeLegacyFailed,
      checkrides:Array.from(checks.children).map(function (row) { return row.read(); }),rules:milestones,
      first_aircraft:Array.from(document.querySelectorAll('[data-marker-aircraft]:checked')).map(function (node) { return Number(node.value); }),
      labels:labels,excluded:Array.from(excluded)};
  }
  function showOptions() {
    var enabled = document.getElementById('markers-enabled');
    document.getElementById('marker-options').hidden = !enabled.checked;
    enabled.setAttribute('aria-expanded', String(enabled.checked));
  }
  function changed() {
    previewGeneration++; clearTimeout(previewTimer);
    previewTargets=previewTargets.filter(function (target) { return panel.contains(target.row); });
    previewTargets.forEach(function (target) { target.entries=[]; target.matching.replaceChildren(); target.update(); });
    status.textContent='';
    if (loaded && document.getElementById('markers-enabled').checked) previewTimer=setTimeout(resolvePreviews,500);
  }
  function apply(data) {
    var saved = data.preferences || {}; aircraft = data.aircraft; flights = data.flights;
    labels = saved.labels || {}; excluded = new Set(saved.excluded || []);
    document.getElementById('markers-enabled').checked = !!saved.enabled;
    showOptions();
    includeLegacyFailed = saved.failed !== false;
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
      var certificatePreview=attachPreview(row,function () { return box.checked ? option[1] : []; },function (entry) { return box.checked && entry.key==='certificate:'+option[0]; });
      box.addEventListener('change',certificatePreview.update);
      if (window.setupEndorsementCalendar) {
        window.setupEndorsementCalendar(day.control,{static:true});
        var wrapper=day.control.closest('.flatpickr-wrapper');
        if (wrapper) wrapper.style.display='block';
      }
      certificateControls.push({name:option[0],checkbox:box,flight:flight.control,date:day.control});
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
      attachPreview(col,function () { return box.checked ? 'First Logged Flight: '+a.aircraft_type : []; },function (entry) { return box.checked && entry.key==='first:'+a.id; });
    });
  }
  async function load() {
    if (loaded) return;
    if (loading) return loading;
    loading = (async function () {
      var response = await fetch(panel.dataset.choicesUrl,{credentials:'same-origin',cache:'no-store'});
      if (!response.ok) throw Error('Unable to Load Marker Options. Please Try Again.');
      apply(await response.json()); loaded = true; changed();
    })();
    try { await loading; } finally { loading = null; }
  }
  document.getElementById('pdf-export-modal').addEventListener('shown.bs.modal',function () {
    load().catch(function (error) { status.textContent=error.message; });
  });
  document.getElementById('markers-enabled').addEventListener('change',showOptions);
  function criteriaChanged(event) { if (!event.target.closest('[data-marker-result]')) changed(); }
  panel.addEventListener('change',criteriaChanged);
  panel.addEventListener('input',criteriaChanged);
  document.getElementById('marker-add-checkride').addEventListener('click',function () { addCheckride(); changed(); });
  document.getElementById('marker-add-rule').addEventListener('click',function () { addRule(); changed(); });
  attachPreview(document.getElementById('marker-total-criteria'),function () { return totalHours().map(function (value,index) { return {label:hoursLabel(value),ruleIndex:index,valid:Number.isFinite(Number(value)) && Number(value)>0}; }).filter(function (item) { return item.valid; }); },function (entry, cfg) { return entry.rule_index < cfg.rules.length-rules.children.length; });
  async function resolvePreviews() {
    var generation=++previewGeneration, cfg=config();
    if (!cfg.enabled) return;
    // Incomplete criteria stay editable; the server validates the full selection on export.
    var ruleIndexes=[];
    var previewCfg=Object.assign({},cfg,{
      certificates:cfg.certificates.filter(function (item) { return item.flight_id; }),
      checkrides:cfg.checkrides.filter(function (item) { return item.flight_id && item.label; }),
      rules:cfg.rules.filter(function (item,index) { var valid=Number.isFinite(Number(item.hours)) && Number(item.hours)>0; if (valid) ruleIndexes.push(index); return valid; })
    });
    try {
      var body=new FormData(); body.set('markers',JSON.stringify(previewCfg)); body.set('csrfmiddlewaretoken',form.querySelector('[name="csrfmiddlewaretoken"]').value);
      var response=await fetch(panel.dataset.previewUrl,{method:'POST',body:body,credentials:'same-origin'});
      var data=await response.json(); if (generation!==previewGeneration) return;
      if (!response.ok) throw Error(data.message || 'Unable to Preview Markers. Please Try Again.');
      data.entries.forEach(function (entry) { if (Number.isInteger(entry.rule_index)) entry.rule_index=ruleIndexes[entry.rule_index]; });
      previewTargets.forEach(function (target) {
        target.entries=data.entries.filter(function (entry) { return target.matches(entry,cfg); });
        target.matching.replaceChildren();
        target.entries.forEach(function (entry) {
          var line=element('label','','form-check mb-1'), box=element('input','','form-check-input');
          box.type='checkbox'; box.checked=entry.included;
          line.appendChild(box); line.appendChild(element('span','Flight '+entry.number+' · '+entry.date.split('-').slice(1).concat(entry.date.split('-')[0]).join('-')+' · '+entry.route,'form-check-label'));
          box.addEventListener('change',function (event) { event.stopPropagation(); if (box.checked) excluded.delete(entry.key); else excluded.add(entry.key); });
          target.matching.appendChild(line);
        });
        target.update();
      });
      status.textContent=data.warnings.join(' ');
    } catch (error) { if (generation===previewGeneration) status.textContent=error.message; }
  }
  form.prepareLogbookMarkers = function () {
    if (loading && !loaded) { status.textContent='Loading Marker Preferences. Please Try Again.'; return false; }
    document.getElementById('id_remember_markers').disabled = !loaded;
    field.value=JSON.stringify(config());
    if (document.getElementById('markers-enabled').checked && !loaded) { status.textContent='Wait for Marker Options to Load, Then Try Again.'; return false; }
    return true;
  };
}());
