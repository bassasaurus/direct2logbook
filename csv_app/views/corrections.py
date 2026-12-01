"""Row correction and possible-duplicate review endpoints."""
from django.shortcuts import redirect, get_object_or_404
import csv
import io
from django.http import HttpResponse
from ..models import CSVImportBatch
from django.contrib.auth.decorators import login_required
from django.views.decorators.http import require_http_methods
from django.db import transaction
from django.views.decorators.csrf import csrf_protect
from ..validation import parse_csv, CSVValidationError
from ..forms import RowCorrectionForm, OverlapReviewForm
from ..rows import stage_rows, included_content, validate_rows, normalize_values
from ..overlaps import unresolved_overlaps
from .guards import preview_guard, records_guard
from .presentation import inspect_context, overlaps_context, review_context, rows_context, render_wizard
from .workflow import resolve_preview


@login_required
@csrf_protect
@require_http_methods(['GET', 'POST'])
@transaction.atomic
def csv_rows_view(request, batch_id):
    batch = get_object_or_404(CSVImportBatch.objects.select_for_update(), pk=batch_id, user=request.user)
    blocked = preview_guard(request, batch)
    if blocked is not None:
        return blocked
    if not batch.mapping_complete:
        return redirect('csv_mapping', batch_id=batch.pk)
    if batch.source_metadata.get('reference_stage'):
        return redirect('csv_records', batch_id=batch.pk)
    if request.method == 'POST' and 'bulk_action' in request.POST:
        return HttpResponse('This correction tool was removed. Reload the row corrections page.', status=400)
    if not batch.row_data:
        batch.row_data = stage_rows(batch.content)
    try:
        page = int(request.POST.get('page', request.GET.get('page', 1)))
    except (TypeError, ValueError):
        page = 1
    batch.rows_complete = False
    batch.records_complete = False
    batch.record_resolution = {}  # Re-match all edited references; never reuse stale identities.
    batch.overlap_review = {}
    batch.save(update_fields=['overlap_review'])
    form = RowCorrectionForm(request.POST if request.method == 'POST' else None, data_rows=batch.row_data, page=page)
    context = inspect_context(request)
    if request.method == 'POST' and form.is_valid():
        batch.row_data = form.corrected()
        errors = validate_rows(request.user, batch.row_data, batch.date_order)
        included = sum(not row['excluded'] for row in batch.row_data['rows'])
        batch.row_count = included
        batch.content = included_content(batch.row_data)
        batch.save()
        destination = request.POST.get('show_page')
        if destination:
            try:
                page = int(destination)
            except ValueError:
                page = 1
            context.update(rows_context(batch, errors=errors, page=page))
        elif not included:
            context.update(rows_context(batch, errors=errors, page=page))
            context['wizard_error'] = 'Include at least one flight before continuing.'
        elif errors:
            first_bad = next(i for i, row in enumerate(batch.row_data['rows']) if row['line'] in errors)
            from ..rows import PAGE_SIZE
            context.update(rows_context(batch, errors=errors, page=first_bad // PAGE_SIZE + 1))
        else:
            batch.row_data = normalize_values(batch.row_data)
            batch.rows_complete = True
            batch.content = included_content(batch.row_data)
            batch.save()
            try:
                context.update(resolve_preview(request.user, batch.content, batch=batch, check_rows=False))
            except CSVValidationError as exc:
                batch.rows_complete = False
                batch.save(update_fields=['rows_complete'])
                context.update(rows_context(batch))
                context['wizard_error'] = str(exc)
    else:
        batch.save(update_fields=['row_data', 'rows_complete', 'records_complete', 'record_resolution'])
        context.update(rows_context(batch, form=form))
    return render_wizard(request, context)


@login_required
@csrf_protect
@require_http_methods(['GET', 'POST'])
@transaction.atomic
def csv_overlaps_view(request, batch_id):
    batch = get_object_or_404(CSVImportBatch.objects.select_for_update(), pk=batch_id, user=request.user)
    blocked = records_guard(request, batch)
    if blocked is not None:
        return blocked
    if not batch.records_complete:
        return redirect('csv_records', batch_id=batch.pk)
    context = inspect_context(request)
    issues = unresolved_overlaps(batch, request.user)
    if not issues:
        return redirect('csv_records', batch_id=batch.pk)
    form = OverlapReviewForm(request.POST if request.method == 'POST' else None, issues=issues)
    if request.method == 'POST' and form.is_valid():
        if not batch.row_data:
            batch.row_data = stage_rows(batch.content)
        excluded = set()
        for issue in form.issues:
            action = form.cleaned_data[f'decision_{issue["line"]}']
            batch.overlap_review[str(issue['line'])] = {'action': action, 'token': issue['token']}
            if action == 'exclude':
                excluded.add(issue['line'])
        for row in batch.row_data['rows']:
            if row['line'] in excluded:
                row['excluded'] = True
                row['exclusion_reason'] = 'Possible duplicate'
        if not any(not row['excluded'] for row in batch.row_data['rows']):
            output = io.StringIO()
            csv.writer(output).writerow(batch.row_data['header'])
            batch.content = output.getvalue()
            batch.row_count = 0
            batch.rows_complete = False
            batch.save(update_fields=['content', 'row_count', 'rows_complete', 'row_data', 'overlap_review'])
            context.update(all_excluded=True, batch=batch, latest_import=None)
        else:
            # Keep resolved account identities and the original source row numbers.
            records = list(csv.reader(io.StringIO(batch.content)))
            for line in excluded:
                records[line - 1] = []
            output = io.StringIO()
            csv.writer(output).writerows(records)
            batch.content = output.getvalue()
            batch.row_count = sum(not row['excluded'] for row in batch.row_data['rows'])
            batch.save(update_fields=['content', 'row_count', 'row_data', 'overlap_review'])
            pending = unresolved_overlaps(batch, request.user)
            if pending:
                context.update(overlaps_context(batch, pending))
            else:
                _, preview = parse_csv(batch.content)
                context.update(review_context(batch, preview))
    else:
        if form.stale:
            context['wizard_error'] = 'Matching entries changed. Review the updated records and choose again.'
            form = OverlapReviewForm(issues=issues)
        context.update(overlaps_context(batch, issues, form))
    return render_wizard(request, context)
