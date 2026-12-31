(function () {
  'use strict';
  var panel = document.querySelector('[data-statistics-panel]');
  if (!panel) return;
  var loaded = false, request = null, generation = 0, displayedYear = null, library = null, charts = [], observer = null;
  function loadLibrary() {
    if (window.echarts) return Promise.resolve(window.echarts);
    if (!library) library = new Promise(function (resolve, reject) {
      var script = document.createElement('script'); script.src = panel.dataset.chartSrc;
      script.onload = function () { resolve(window.echarts); };
      script.onerror = function () { library = null; script.remove(); reject(new Error('Charts unavailable')); };
      document.head.appendChild(script);
    });
    return library;
  }
  function dispose() {
    if (observer) observer.disconnect();
    charts.forEach(function (chart) { chart.dispose(); }); charts = [];
  }
  function draw() {
    var dataElement = panel.querySelector('#statistics-chart-data');
    if (!dataElement) return;
    var data = JSON.parse(dataElement.textContent);
    loadLibrary().then(function (echarts) {
      if (!panel.contains(dataElement)) return;
      dispose();
      panel.querySelectorAll('[data-statistics-chart]').forEach(function (element) {
        var chart = echarts.init(element, null, { renderer: 'svg' });
        var kind = element.dataset.statisticsChart;
        function option() {
          var css = getComputedStyle(document.documentElement);
          var text = css.getPropertyValue('--bs-body-color').trim() || '#243d57';
          var muted = css.getPropertyValue('--bs-secondary-color').trim() || '#687281';
          var border = css.getPropertyValue('--bs-border-color').trim() || '#dfe3e9';
          var dark = document.documentElement.dataset.bsTheme === 'dark';
          var horizontal = kind === 'aircraft' || element.clientWidth < 480;
          var rows = kind === 'months' ? data.months : data.aircraft;
          var label = { show: true, position: horizontal ? 'right' : 'top', color: text, fontSize: 11,
            formatter: function (item) { var row = rows[item.dataIndex]; return row.hours + ' hr' + (kind === 'aircraft' ? '\n' + row.percent + '%' : ''); } };
          return { backgroundColor: 'transparent', aria: { enabled: true },
            animation: !window.matchMedia('(prefers-reduced-motion: reduce)').matches, animationDuration: 250,
            grid: { top: 18, left: horizontal ? 58 : 52, right: horizontal ? 66 : 24, bottom: horizontal ? 28 : 8, containLabel: horizontal },
            textStyle: { fontFamily: getComputedStyle(panel).fontFamily, color: text },
            tooltip: { trigger: 'axis', renderMode: 'richText', valueFormatter: function (value) { return value + ' hr'; } },
            xAxis: horizontal ? { type: 'value', splitLine: { lineStyle: { color: border, type: 'dashed' } }, axisLabel: { color: muted } }
              : { type: 'category', data: rows.map(function (r) { return r.label; }), axisLine: { lineStyle: { color: border } }, axisTick: { show: false }, axisLabel: { show: false } },
            yAxis: horizontal ? { type: 'category', inverse: true, data: rows.map(function (r) { return r.label; }), axisLine: { show: false }, axisTick: { show: false }, axisLabel: { color: text } }
              : { type: 'value', splitLine: { lineStyle: { color: border, type: 'dashed' } }, axisLabel: { color: muted } },
            series: [{ type: 'bar', name: 'Flight Hours', data: rows.map(function (r) { return Number(r.hours); }), barMaxWidth: 26,
              itemStyle: { color: new echarts.graphic.LinearGradient(0, 0, horizontal ? 1 : 0, horizontal ? 0 : 1,
                [{ offset: 0, color: dark ? '#a8c7ff' : '#3468ce' }, { offset: 1, color: dark ? '#638ccd' : '#90b1ef' }]), borderRadius: horizontal ? [0, 4, 4, 0] : [4, 4, 0, 0] }, label: label }] };
        }
        if (kind === 'aircraft') element.style.height = Math.max(180, data.aircraft.length * 32 + 50) + 'px';
        function alignMonthLinks() {
          if (kind !== 'months') return;
          var links = element.parentElement.querySelector('.statistics-month-links');
          if (links) links.classList.toggle('statistics-month-links-compact', element.clientWidth < 480);
        }
        alignMonthLinks();
        chart.setOption(option(), { notMerge: true }); charts.push(chart);
        chart.updateStatsTheme = function () { alignMonthLinks(); chart.setOption(option(), { notMerge: true }); };
      });
      observer = new ResizeObserver(function () { charts.forEach(function (chart) { chart.resize(); chart.updateStatsTheme(); }); });
      panel.querySelectorAll('[data-statistics-chart]').forEach(function (element) { observer.observe(element); });
    }).catch(function () {
      panel.querySelectorAll('[data-statistics-fallback]').forEach(function (element) { element.hidden = false; });
      panel.querySelectorAll('details').forEach(function (details) { details.open = true; });
      panel.querySelectorAll('[data-statistics-chart]').forEach(function (element) { element.hidden = true; });
    });
  }
  function displayDistanceUnit(unit) {
    var values = panel.querySelector('#statistics-lifetime-values'), value = panel.querySelector('[data-lifetime-value]');
    if (!values || !value) return;
    var selected = panel.querySelector('[data-distance-unit].active');
    unit = unit || panel.distanceUnit || (selected && selected.dataset.distanceUnit) || 'nm';
    var distances = JSON.parse(values.textContent);
    if (!Object.prototype.hasOwnProperty.call(distances, unit)) return;
    panel.distanceUnit = unit; value.textContent = distances[unit] + ' ' + ({nm:'NM',mi:'mi',km:'km'}[unit]);
    var leg = panel.querySelector('[data-leg-distance]');
    if (leg) leg.textContent = leg.dataset[unit];
    var annual = panel.querySelector('[data-distance-value]');
    var annualValues = panel.querySelector('#statistics-distance-values');
    if (annual && annualValues) annual.textContent = JSON.parse(annualValues.textContent)[unit];
    panel.querySelectorAll('[data-distance-unit]').forEach(function (button) {
      button.classList.toggle('active', button.dataset.distanceUnit === unit);
      button.setAttribute('aria-pressed', String(button.dataset.distanceUnit === unit));
    });
  }
  function load(year) {
    // Download chart code alongside the report rather than waiting for its HTML.
    loadLibrary().catch(function () { /* draw() provides the accessible fallback. */ });
    var id = ++generation;
    if (request) request.abort();
    request = new AbortController();
    var status = panel.querySelector('[data-statistics-status]');
    if (status) status.textContent = loaded ? 'Updating' : 'Loading Stats…';
    panel.setAttribute('aria-busy', 'true');
    var url = new URL(panel.dataset.url, window.location.origin);
    if (year) url.searchParams.set('year', year);
    fetch(url, { credentials: 'same-origin', signal: request.signal, headers: { Accept: 'text/html' } }).then(function (response) {
      if (!response.ok || response.redirected) throw new Error('Stats unavailable');
      return response.text();
    }).then(function (html) {
      if (id !== generation) return;
      dispose(); panel.innerHTML = html; displayDistanceUnit(); loaded = true; displayedYear = panel.querySelector('[data-statistics-year]').value; draw();
      if (year) panel.querySelector('[data-statistics-year]').focus({ preventScroll: true });
    }).catch(function (error) {
      if (id !== generation || error.name === 'AbortError') return;
      if (status) {
        status.textContent = 'Stats Could Not Be Loaded. '; status.classList.add('text-danger');
        var retry = document.createElement('button'); retry.type = 'button'; retry.className = 'btn btn-outline-secondary btn-sm';
        retry.dataset.statisticsRetry = year || ''; retry.textContent = 'Retry'; status.appendChild(retry);
      }
      var select = panel.querySelector('[data-statistics-year]');
      if (select && displayedYear) select.value = displayedYear;
    }).finally(function () { if (id === generation) panel.removeAttribute('aria-busy'); });
  }
  document.addEventListener('shown.bs.tab', function (event) {
    if (event.target.matches('[data-airport-ranking-title]')) {
      var title = panel.querySelector('h5[data-airport-ranking-title]');
      if (title) title.textContent = event.target.dataset.airportRankingTitle;
    }
    if (event.target.id === 'statistics-tab') { if (!loaded) load(); else charts.forEach(function (chart) { chart.resize(); }); }
  });
  panel.addEventListener('click', function (event) {
    var unit = event.target.closest('[data-distance-unit]');
    if (unit) displayDistanceUnit(unit.dataset.distanceUnit);
    if (event.target.hasAttribute('data-statistics-retry')) load(event.target.dataset.statisticsRetry);
  });
  panel.addEventListener('change', function (event) { if (event.target.matches('[data-statistics-year]')) load(event.target.value); });
  new MutationObserver(function () { charts.forEach(function (chart) { chart.updateStatsTheme(); }); })
    .observe(document.documentElement, { attributes: true, attributeFilter: ['data-bs-theme'] });
}());
