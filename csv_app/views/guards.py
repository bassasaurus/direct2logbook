"""CSV preview edit-state and stage-order checks."""
from django.shortcuts import redirect
from django.http import HttpResponse
from ..models import CSVImportBatch
from .presentation import render_wizard


def records_guard(request, batch):
    blocked = preview_guard(request, batch)
    if blocked is not None:
        return blocked
    if not batch.mapping_complete:
        return redirect('csv_mapping', batch_id=batch.pk)
    if batch.source_metadata.get('reference_stage'):
        return
    if not batch.rows_complete:
        return redirect('csv_rows', batch_id=batch.pk)
    if batch.date_order == 'pending':
        return redirect('csv_date_order', batch_id=batch.pk)


def preview_guard(request, batch, *, context=None):
    """Block editing expired/submitted previews, preserving each response format.

    Do not use this for import submission/status: retries of an already submitted
    import must remain idempotent and must still be able to report progress.
    """
    if batch.is_expired:
        message = 'This CSV preview has expired. Upload and inspect the file again.'
        status = 410
    elif batch.status != CSVImportBatch.Status.PREVIEW or batch.completed:
        message = 'This import has already been submitted.'
        status = 409
    else:
        return None
    if context is None:
        return HttpResponse(message, status=status)
    context['wizard_error'] = message if status == 410 else (
        'This import has already been submitted. Check its progress before starting another.')
    return render_wizard(request, context, status=status)
