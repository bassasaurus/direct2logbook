"""Transitions between reference resolution and flight review."""
from ..models import CSVImportBatch
from ..validation import parse_csv
from ..forms import DateOrderForm, RecordResolutionForm
from ..records import RecordResolution, validate_record_snapshot
from ..rows import stage_rows, included_content, validate_rows, normalize_values, serialize
from ..dates import interpret_dates, AmbiguousDates
from ..summary import note_route_conversion
from ..airports import normalize_airport_routes
from .presentation import records_context, review_context, rows_context


def resolve_preview(user, content, batch=None, filename='', check_rows=True, source_digest='', source_metadata=None):
    batch = batch or CSVImportBatch(user=user, source_digest=source_digest, records_complete=False, rows_complete=False)
    if source_digest:
        batch.source_digest = source_digest
    if source_metadata is not None:
        batch.source_metadata = source_metadata
    if check_rows:
        from ..flight_rules import apply_account_rule_default
        content = apply_account_rule_default(content, user)
        batch.row_data = stage_rows(content)
        excluded_registrations = set(batch.column_mapping.get('aircraft', {}).get('excluded_registrations', []))
        for row in batch.row_data['rows']:
            if row['line'] in batch.source_metadata.get('excluded_source_lines', []) or row['values'][2].strip().upper() in excluded_registrations:
                row['excluded'] = True
                row['exclusion_reason'] = 'Excluded during aircraft type review.'
        if batch.column_mapping.get('_xc_mode', {}).get('value') == 'review':
            for row in batch.row_data['rows']:
                from ..role_history import has_role
                row['needs_xc_review'] = not has_role(row['values'][17]) and not row['values'][7].strip()
        batch.row_data['record_choices'] = batch.source_metadata.get('record_choices', {})
        batch.row_data['role_times'] = batch.source_metadata.get('role_times', False)
        batch.row_data['source_errors'] = batch.source_metadata.get('source_errors', {})
        batch.content = content
        batch.mapping_complete = True
        batch.row_count = len(batch.row_data['rows'])
        if batch.source_metadata.get('references_first'):
            batch.source_metadata['reference_stage'] = True
            batch.save()
            return finish_references(user, batch)
        errors = validate_rows(user, batch.row_data)
        batch.rows_complete = not bool(errors)
        batch.save()
        if errors:
            return rows_context(batch, errors=errors)
        batch.row_data = normalize_values(batch.row_data)
        content = included_content(batch.row_data)
        batch.save(update_fields=['row_data'])
    try:
        interpreted, order = interpret_dates(content, batch.date_order if not check_rows and batch.date_order in ('mdy', 'dmy') else 'auto')
    except AmbiguousDates as ambiguity:
        provisional, _ = interpret_dates(content, 'mdy')
        rows, _ = parse_csv(provisional)
        original_content = content
        content = normalize_airport_routes(content, rows)
        note_route_conversion(batch, original_content, content)
        batch.content, batch.date_order, batch.row_count = content, 'pending', len(rows)
        batch.mapping_complete = True
        batch.save()
        return dict(date_choice=True, date_form=DateOrderForm(), date_examples=ambiguity.examples,
                    batch=batch, row_count=batch.row_count, latest_import=None)
    rows, preview = parse_csv(interpreted)
    original_content = interpreted
    interpreted = normalize_airport_routes(interpreted, rows)
    note_route_conversion(batch, original_content, interpreted)
    _, preview = parse_csv(interpreted)
    batch.content, batch.date_order, batch.row_count = interpreted, order, len(rows)
    batch.mapping_complete = True
    batch.save()
    return finish_records(user, batch, filename)


def finish_records(user, batch, filename=''):
    if batch.records_complete and batch.record_resolution.get('snapshot'):
        validate_record_snapshot(batch, user)
        _, preview = parse_csv(batch.content)
        return review_context(batch, preview, filename)
    resolution = RecordResolution(user, batch.content, batch.record_resolution)
    if resolution.issues:
        batch.records_complete = False
        batch.save(update_fields=['records_complete'])
        return records_context(batch, RecordResolutionForm(user=user, resolution=resolution))
    resolution.saved.pop('needs_review', None)
    batch.error_message = ''
    batch.content, batch.record_resolution = resolution.normalized()
    if batch.row_data:
        current = stage_rows(batch.content)
        current_rows = {row['line']: row for row in current['rows']}
        for row in batch.row_data['rows']:
            if row['line'] in current_rows:
                row['values'] = current_rows[row['line']]['values']
        errors = validate_rows(user, batch.row_data, batch.date_order)
        if errors:
            batch.rows_complete = False
            batch.records_complete = False
            batch.save(update_fields=['content', 'record_resolution', 'row_data', 'rows_complete', 'records_complete', 'error_message'])
            return rows_context(batch, errors=errors)
    batch.records_complete = True
    batch.save(update_fields=['content', 'record_resolution', 'records_complete', 'row_data', 'error_message'])
    _, preview = parse_csv(batch.content)
    return review_context(batch, preview, filename)


def finish_references(user, batch):
    """Resolve aircraft, then registrations, before reviewing flight values."""
    # Resolve known identities first; unidentified rows remain intact for Flights.
    # Blank placeholders preserve source row numbers and exclusion provenance.
    import csv, io
    records = list(csv.reader(io.StringIO(included_content(batch.row_data))))
    if not any(row and row[1].strip() for row in records[1:]):
        batch.source_metadata['reference_stage'] = False
        batch.rows_complete = False
        batch.save(update_fields=['source_metadata', 'rows_complete'])
        return rows_context(batch)
    content = serialize(records[0], [row if row and row[1].strip() else [] for row in records[1:]])
    resolution = RecordResolution(user, content, batch.record_resolution, reference_only=True)
    if resolution.issues:
        batch.content = content
        batch.save(update_fields=['content'])
        return records_context(batch, RecordResolutionForm(user=user, resolution=resolution))
    batch.content, batch.record_resolution = resolution.normalized()
    batch.source_metadata['reference_stage'] = False
    batch.source_metadata['references_first'] = False
    batch.save(update_fields=['content', 'record_resolution', 'source_metadata'])
    # Keep exclusions and source row indexes while applying confirmed identities.
    current = {row['line']: row for row in stage_rows(batch.content)['rows']}
    for row in batch.row_data['rows']:
        if row['line'] in current:
            row['values'] = current[row['line']]['values']
    errors = validate_rows(user, batch.row_data)
    batch.rows_complete = not bool(errors)
    batch.save(update_fields=['row_data', 'rows_complete'])
    if errors:
        return rows_context(batch, errors=errors)
    batch.row_data = normalize_values(batch.row_data)
    batch.content = included_content(batch.row_data)
    batch.save(update_fields=['row_data', 'content'])
    return resolve_preview(user, batch.content, batch=batch, check_rows=False)


def finish_record_review(user, batch):
    """Continue reference-first imports through aircraft/tailnumbers before rows."""
    if batch.source_metadata.get('reference_stage'):
        return finish_references(user, batch)
    return finish_records(user, batch)
