"""File inspection, worksheet selection and initial format recognition."""
from django.shortcuts import get_object_or_404
from ..models import CSVImportBatch
from django.contrib.auth.decorators import login_required
from django.views.decorators.http import require_http_methods
from django.db import transaction
from django.views.decorators.csrf import csrf_protect
from ..validation import CSVValidationError, MAX_BYTES
from ..forms import InspectForm, ColumnMappingForm
from ..formats import prepare_csv, ColumnsNeedMapping
from ..mapping import read_source, source_record_choices
from ..duplicates import upload_digest, submitted_copy
from .presentation import inspect_context, mapping_context, workbook_context, render_wizard
from .workflow import resolve_preview


@login_required
@csrf_protect
@require_http_methods(['GET', 'POST'])
def csv_inspect_view(request):
    form = InspectForm(request.POST or None, request.FILES or None)
    context = inspect_context(request, form)
    if request.method == 'POST':
        request.session.pop('file', None)
        if form.is_valid():
            try:
                from ..workbooks import read_upload
                upload = form.cleaned_data['file']
                tables = read_upload(upload.read(MAX_BYTES + 1), upload.name)
                if len(tables) > 1:
                    batch = CSVImportBatch.objects.create(user=request.user, content='', row_count=0,
                        mapping_complete=False, records_complete=False, rows_complete=False,
                        source_metadata={'workbook_tables': tables, 'filename': upload.name})
                    context.update(workbook_context(batch))
                else:
                    context.update(review_source(request, tables[0]['content'], upload.name))
            except UnicodeDecodeError:
                form.add_error('file', 'Save the CSV with UTF-8 encoding.')
            except CSVValidationError as exc:
                form.add_error('file', str(exc))
    return render_wizard(request, context)


def review_source(request, original, filename='', batch=None):
    digest = upload_digest(original)
    previous = submitted_copy(request.user, digest)
    if previous is not None:
        return {'latest_import': previous, 'duplicate_upload': (
            'This file has already been imported. No flights were added.' if previous.completed else
            'This file is already being imported. Check its progress below.')}
    try:
        _, content = prepare_csv(original)
    except ColumnsNeedMapping:
        table = read_source(original, user=request.user)
        batch = batch or CSVImportBatch(user=request.user)
        batch.content, batch.source_digest, batch.row_count = original, digest, table.row_count
        batch.mapping_complete = batch.records_complete = batch.rows_complete = False
        batch.source_metadata = {}
        batch.save()
        return mapping_context(batch, ColumnMappingForm(table=table, defer_registry=True))
    table = read_source(original, user=request.user)
    source_form = ColumnMappingForm(table=table)
    notes = [row['label'] + ': ' + row['conversion'] for row in source_form.rows() if row['conversion']]
    return resolve_preview(request.user, content, batch=batch, filename=filename, source_digest=digest,
        source_metadata={'references_first': True, 'time_units': 'hours', 'conversion_notes': notes, 'record_choices': source_record_choices(table)})


@login_required
@csrf_protect
@require_http_methods(['POST'])
@transaction.atomic
def csv_workbook_view(request, batch_id):
    batch = get_object_or_404(CSVImportBatch.objects.select_for_update(), pk=batch_id, user=request.user,
                             status=CSVImportBatch.Status.PREVIEW, completed=False)
    context = inspect_context(request)
    tables = batch.source_metadata.get('workbook_tables')
    if batch.is_expired:
        context['wizard_error'] = 'This preview expired. Choose the file again.'
    elif not tables:
        context['wizard_error'] = 'This worksheet has already been selected. Continue with the current preview.'
    else:
        try:
            selected = int(request.POST.get('worksheet', ''))
            if selected < 0 or selected >= len(tables):
                raise ValueError()
        except (ValueError, TypeError):
            context.update(workbook_context(batch, 'Choose a worksheet or table.'))
        else:
            try:
                context.update(review_source(request, tables[selected]['content'], batch.source_metadata.get('filename', ''), batch=batch))
            except CSVValidationError as exc:
                context.update(workbook_context(batch, str(exc)))
    return render_wizard(request, context)
