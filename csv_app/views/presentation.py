"""Template contexts and progress payloads shared by CSV wizard stages."""
from django.core.paginator import Paginator
from django.utils import timezone
from django.shortcuts import render, reverse
from ..models import CSVImportBatch, CSV_PREVIEW_MAX_AGE
from django.db.models import F, Q
from ..validation import MAX_BYTES, MAX_ROWS
from ..forms import InspectForm, RowCorrectionForm, OverlapReviewForm
from ..rows import validate_rows
from ..dates import DATE_ORDER_LABELS
from ..mapping import HOUR_FIELDS
from ..summary import import_summary
from ..overlaps import unresolved_overlaps


def workbook_context(batch, error=''):
    return {'workbook_batch': batch, 'workbook_tables': [
        {'value': index, 'name': table['name']} for index, table in enumerate(batch.source_metadata['workbook_tables'])],
        'workbook_error': error}


def rows_context(batch, form=None, errors=None, page=1):
    errors = errors if errors is not None else validate_rows(batch.user, batch.row_data, batch.date_order)
    form = form or RowCorrectionForm(data_rows=batch.row_data, page=page, errors=errors)
    form.row_errors = errors
    excluded = sum(row['excluded'] for row in batch.row_data['rows'])
    return dict(row_choice=True, row_form=form, correction_rows=form.rows(), batch=batch,
        included_count=len(batch.row_data['rows']) - excluded, excluded_count=excluded,
        error_count=len(errors), latest_import=None,
        previous_page=form.page - 1 if form.page > 1 else None,
        next_page=form.page + 1 if form.page < form.page_count else None)


def records_context(batch, form):
    return dict(record_choice=True, record_form=form, record_rows=form.rows(),
                aircraft_stage=form.aircraft_stage, remaining=len(form.resolution.issues),
                record_review_message=batch.error_message if batch.record_resolution.get('needs_review') else '',
                batch=batch, row_count=batch.row_count, latest_import=None)


def mapping_context(batch, form):
    rows = form.rows()
    return dict(mapping_choice=True, mapping_form=form, batch=batch, row_count=batch.row_count,
                source_notices=form.table.notices, needs_time_units=form.fields['time_units'].required,
                show_time_units=form.show_time_units,
                block_checks=form.block_checks(), block_check_count=len(form.block_checks()),
                uses_block_times=form.uses_block_times, mapping_native_times=form.table.role_times,
                mapping_dependencies=form.table.dependencies,
                mapping_column_formats=form.table.column_formats, mapping_sample_rows=[record for record in form.table.records if any(record)][:3],
                mapping_route_columns=[str(index) for index, target in form.table.derived.items() if target == 'route'],
                mapping_hour_fields=sorted(HOUR_FIELDS),
                mapping_rows=[row for row in rows if row['target'] not in ('departure', 'destination', 'block out', 'block in')],
                conversion_mapping_rows=[row for row in rows if row['target'] in ('departure', 'destination', 'block out', 'block in')],
                required_mapping_rows=[row for row in rows if row['group'] == 'required'],
                review_mapping_rows=[row for row in rows if row['group'] == 'review'],
                matched_mapping_rows=[row for row in rows if row['group'] == 'matched'],
                extra_mapping_rows=[row for row in rows if row['group'] == 'optional'],
                unused_columns=form.unused_columns(),
                source_columns=form.source_columns(),
                registry_available=form.registry_available, registry_rows=form.registry_rows,
                registry_error=form.registry_error,
                latest_import=None)


def overlaps_context(batch, issues, form=None):
    form = form or OverlapReviewForm(issues=issues)
    return dict(overlap_choice=True, batch=batch, overlap_form=form, overlap_rows=form.rows(),
                overlap_remaining=len(issues), latest_import=None)


def inspect_context(request, form=None):
    return {
        'csv_max_bytes': MAX_BYTES, 'csv_max_mb': MAX_BYTES // (1024 * 1024), 'csv_max_rows_label': f'{MAX_ROWS:,}',
        'inspect_form': form or InspectForm(), 'title': 'CSV Upload', 'page_title': 'Import Logbook',
        'home_link': reverse('home'), 'parent_link': reverse('profile'),
        'parent_name': 'Profile',
        'latest_import': CSVImportBatch.objects.filter(
            Q(status__in=[CSVImportBatch.Status.QUEUED, CSVImportBatch.Status.PROCESSING, CSVImportBatch.Status.UNCONFIRMED]) |
            Q(status=CSVImportBatch.Status.PREVIEW, record_resolution__needs_review=True, created_at__gt=timezone.now() - CSV_PREVIEW_MAX_AGE),
            user=request.user, completed=False,
        ).order_by(F('submitted_at').desc(nulls_last=True), '-created_at').first(),
    }


def review_context(batch, preview, filename='', page=1):
    pending = unresolved_overlaps(batch, batch.user)
    if pending:
        return overlaps_context(batch, pending)
    summary = import_summary(batch)
    preview_page = Paginator(preview, 50).get_page(page)
    return dict(excluded_count=summary['excluded_count'], file=preview_page.object_list, preview_page=preview_page, preview_ready=True,
                row_count=summary['entry_count'], batch=batch, latest_import=None,
                csv_filename=filename, date_order_label=DATE_ORDER_LABELS.get(batch.date_order, 'Dates recognized'),
                import_summary=summary, preview_warnings=summary['warnings'])


def csv_import_status_data(batch):
    messages = {
        'preview': 'Your CSV preview is ready to import.',
        'queued': f'Import queued: {batch.row_count} entries. You can leave this page and check back later.',
        'unconfirmed': 'Queue submission could not be confirmed. Check progress here before starting another import.',
        'processing': f'Importing {batch.row_count} entries. Changes will appear together when the import finishes.',
        'completed': f'Import complete: {batch.row_count} entries.',
        'needs_review': batch.error_message,
        'expired': 'This CSV preview has expired. Upload and inspect the file again.',
        'failed': batch.error_message or 'The import could not finish. Upload and inspect the file again.',
    }
    status = batch.status
    if batch.completed:
        status = CSVImportBatch.Status.COMPLETED
    elif batch.is_expired:
        status = 'expired'
    elif batch.status == CSVImportBatch.Status.PREVIEW and batch.record_resolution.get('needs_review'):
        status = 'needs_review'
    payload = {
        'status': status, 'row_count': batch.row_count,
        'imported_count': batch.row_count if batch.completed else 0,
        'message': messages[status],
        'status_url': reverse('csv_import_status', args=[batch.pk]),
    }
    if status == 'needs_review':
        payload['review_url'] = reverse('csv_records', args=[batch.pk])
        payload['review_label'] = 'Correct aircraft/tailnumber'
    return payload


def render_wizard(request, context, *, status=200):
    """Render the common wizard shell without changing a stage's HTTP status."""
    return render(request, 'csv_app/inspect_csv.html', context, status=status)
