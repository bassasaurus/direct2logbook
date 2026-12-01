"""Final preview, queue submission and import-progress endpoints."""
from .guards import preview_guard
from django.shortcuts import reverse, redirect, get_object_or_404
from django.http import JsonResponse, Http404
from ..submission import queue_csv_import
from ..models import CSVImportBatch
import uuid
from django.contrib.auth.decorators import login_required
from django.views.decorators.http import require_GET, require_POST
from django.db import transaction
from django.views.decorators.csrf import csrf_protect
from ..validation import parse_csv, CSVValidationError, CSVPreviewExpired
from ..records import RecordReviewRequired, reopen_record_review
from ..overlaps import OverlapReviewRequired
import logging
from .presentation import csv_import_status_data, inspect_context, review_context, render_wizard

logger = logging.getLogger('django.csv_app')


@login_required
@require_GET
def csv_preview_view(request, batch_id):
    batch = get_object_or_404(CSVImportBatch, pk=batch_id, user=request.user)
    context = inspect_context(request)
    blocked = preview_guard(request, batch, context=context)
    if blocked is not None:
        return blocked
    if not batch.mapping_complete:
        return redirect('csv_mapping', batch_id=batch.pk)
    if not batch.rows_complete:
        return redirect('csv_rows', batch_id=batch.pk)
    if batch.date_order == 'pending':
        return redirect('csv_date_order', batch_id=batch.pk)
    if not batch.records_complete or batch.record_resolution.get('needs_review'):
        return redirect('csv_records', batch_id=batch.pk)
    try:
        _, preview = parse_csv(batch.content)
        context.update(review_context(batch, preview, page=request.GET.get('page', 1)))
    except CSVValidationError as exc:
        context['wizard_error'] = str(exc)
        return render_wizard(request, context, status=400)
    return render_wizard(request, context)


@transaction.non_atomic_requests
@login_required
@require_POST
@csrf_protect
def csv_upload_view(request):
    try:
        batch_id = uuid.UUID(request.POST.get('batch_id', ''))
    except (ValueError, TypeError, AttributeError):
        return JsonResponse({'message': 'Inspect a valid CSV file before importing.'}, status=400)
    try:
        batch, duplicate = queue_csv_import(request.user, batch_id)
        count = batch.row_count
    except CSVPreviewExpired as exc:
        return JsonResponse({'message': str(exc)}, status=410)
    except RecordReviewRequired:
        batch = reopen_record_review(request.user, batch_id)
        return JsonResponse(csv_import_status_data(batch), status=409 if batch.record_resolution.get('needs_review') else 202)
    except OverlapReviewRequired as exc:
        return JsonResponse({'message': str(exc) + ' No flights were imported.', 'review_url': reverse('csv_overlaps', args=[batch_id])}, status=400)
    except CSVValidationError as exc:
        return JsonResponse({'message': str(exc) + ' No flights were imported.'}, status=400)
    except Http404:
        raise
    except Exception:
        logger.exception('CSV import failed user_id=%s', request.user.pk)
        return JsonResponse({'message': 'Completion could not be confirmed. Retry this same confirmation to check without importing duplicates.'}, status=503)
    payload = csv_import_status_data(batch)
    payload['already_submitted'] = duplicate
    payload['already_completed'] = batch.completed and duplicate
    code = 200 if batch.completed else (503 if batch.status == CSVImportBatch.Status.UNCONFIRMED else
                                       409 if batch.status == CSVImportBatch.Status.FAILED else 202)
    return JsonResponse(payload, status=code)


@login_required
@require_GET
def csv_import_status(request, batch_id):
    from django.shortcuts import get_object_or_404
    batch = get_object_or_404(CSVImportBatch, pk=batch_id, user=request.user)
    response = JsonResponse(csv_import_status_data(batch))
    response['Cache-Control'] = 'no-store'
    return response
