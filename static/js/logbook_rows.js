(function () {
  'use strict';
  var table = document.getElementById('logbook');
  if (!table) return;
  function bindToggle(kind, labelText) {
  var showAll = false;
  var allPreviews = [];
  var allToggle = document.getElementById('logbook-show-' + kind);
  var preferenceKey = allToggle && allToggle.getAttribute('data-preference-key');
  try { showAll = Boolean(preferenceKey) && window.sessionStorage.getItem(preferenceKey) === 'true'; } catch (_) { /* Storage may be disabled. */ }
  function createPreview(row) {
    var cell = row.querySelector('[data-flight-' + kind + ']');
    var remarks = cell ? cell.textContent.trim() : '';
    if (!remarks || remarks === '-') return;
    var preview = document.createElement('tr');
    preview.className = 'logbook-remarks-preview';
    var contentCell = document.createElement('td');
    contentCell.colSpan = row.cells.length;
    var content = document.createElement('div');
    content.className = 'logbook-remarks-content';
    var label = document.createElement('strong');
    label.textContent = labelText + ': ';
    content.appendChild(label);
    cell.childNodes.forEach(function (node) {
      content.appendChild(node.cloneNode(true));
    });
    contentCell.appendChild(content);
    preview.appendChild(contentCell);
    row.after(preview);
    return preview;
  }
  function renderRemarks() {
    var markers = kind === 'remarks' ? '.logbook-page-remarks' : '.logbook-page-lesson';
    document.querySelectorAll(markers).forEach(function (marker) { marker.hidden = !showAll; });
    allPreviews.forEach(function (row) { row.remove(); });
    allPreviews = [];
    table.querySelectorAll('[data-flight-detail]').forEach(function (row) {
      var detail = showAll ? createPreview(row) : null;
      if (detail) allPreviews.push(detail);
    });
    allToggle.textContent = (showAll ? 'Hide ' : 'Show ') + labelText;
    allToggle.setAttribute('aria-pressed', showAll ? 'true' : 'false');
  }
  if (allToggle) {
    renderRemarks();
    allToggle.addEventListener('click', function () {
      showAll = !showAll;
      try { if (preferenceKey) window.sessionStorage.setItem(preferenceKey, String(showAll)); } catch (_) { /* Keep the toggle usable without storage. */ }
      renderRemarks();
    });
  }
  }
  bindToggle('remarks', 'Remarks');
  bindToggle('lessons', 'Lessons');
  table.addEventListener('click', function (event) {
    if (event.target.closest('a, button, input, select, textarea, label')) return;
    if (event.button !== 0 || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
    if (window.getSelection().toString()) return;
    var row = event.target.closest('[data-flight-detail]');
    if (row) window.location.assign(row.dataset.flightDetail);
  });
}());
