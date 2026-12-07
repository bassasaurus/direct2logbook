"""Column matching and date-order confirmation endpoints."""
from .guards import preview_guard
from django.shortcuts import redirect, get_object_or_404
from django.http import JsonResponse
from ..models import CSVImportBatch
from django.contrib.auth.decorators import login_required
from django.views.decorators.http import require_http_methods
from django.db import transaction
from django.views.decorators.csrf import csrf_protect
from ..validation import parse_csv, CSVValidationError
from ..forms import DateOrderForm, ColumnMappingForm
from ..dates import interpret_dates, AmbiguousDates
from ..mapping import read_source, normalize_mapping, source_record_choices
from .presentation import inspect_context, mapping_context, render_wizard
from .workflow import resolve_preview, finish_record_review


@login_required
@csrf_protect
@require_http_methods(['GET', 'POST'])
@transaction.atomic
def csv_mapping_view(request, batch_id):
    batch = get_object_or_404(CSVImportBatch.objects.select_for_update(), pk=batch_id, user=request.user)
    context = inspect_context(request)
    blocked = preview_guard(request, batch, context=context)
    if blocked is not None:
        return blocked
    if batch.mapping_complete:
        return redirect('csv_date_order', batch_id=batch.pk)
    table = read_source(batch.content, user=request.user)
    if request.method == 'POST' and request.POST.get('lookup_aircraft') == '1':
        initial = request.POST.dict()
        initial['map_1'] = 'registry'
        form = ColumnMappingForm(table=table, initial=initial)
        context.update(mapping_context(batch, form))
        return render_wizard(request, context)
    legacy_registry = request.method == 'POST' and any(name.startswith('registry_') for name in request.POST)
    initial = batch.column_mapping.get('_pending_columns', {})
    form = ColumnMappingForm(request.POST if request.method == 'POST' else None, table=table,
                             initial=initial, defer_registry=not legacy_registry)
    if request.method == 'POST' and request.POST.get('validate_only') == '1':
        valid = form.is_valid()
        return JsonResponse({'valid': valid, 'errors': form.errors.get_json_data(),
                             'role_history_preview': getattr(form, 'role_history_preview', []), 'year_required': form.needs_year_confirmation, 'block_checks': form.block_checks(),
                             'mapping_requirements': {name: field.required for name, field in form.fields.items() if name.startswith('map_')}})
    if request.method == 'POST' and form.is_valid():
        if form.cleaned_data['mapping'].get('aircraft', {}).get('pending_registry'):
            previous = batch.column_mapping
            pending = {name: form[name].value() or '' for name in form.fields}
            progress = previous.get('_registry_progress', {}) if str(previous.get('_pending_columns', {}).get('map_2', '')) == str(pending.get('map_2', '')) else {}
            batch.column_mapping = {'_pending_columns': pending, '_registry_progress': progress}
            batch.save(update_fields=['column_mapping'])
            return redirect('csv_aircraft_lookup', batch_id=batch.pk)
        finish_column_mapping(request, batch, table, form, context, references_first=True)
    else:
        context.update(mapping_context(batch, form))
    return render_wizard(request, context)


@login_required
@csrf_protect
@require_http_methods(['GET', 'POST'])
@transaction.atomic
def csv_date_order_view(request, batch_id):
    batch = get_object_or_404(CSVImportBatch.objects.select_for_update(), pk=batch_id, user=request.user)
    context = inspect_context(request)
    blocked = preview_guard(request, batch, context=context)
    if blocked is not None:
        return blocked
    if not batch.mapping_complete:
        return redirect('csv_mapping', batch_id=batch.pk)
    if not batch.rows_complete:
        return redirect('csv_rows', batch_id=batch.pk)
    if batch.date_order != 'pending':
        try:
            context.update(finish_record_review(request.user, batch))
        except CSVValidationError as exc:
            context['wizard_error'] = str(exc)
        return render_wizard(request, context)
    form = DateOrderForm(request.POST if request.method == 'POST' else None)
    try:
        if request.method == 'POST' and form.is_valid():
            interpreted, order = interpret_dates(batch.content, form.cleaned_data['date_order'])
            _, preview = parse_csv(interpreted)
            batch.content = interpreted
            batch.date_order = order
            batch.save(update_fields=['content', 'date_order'])
            context.update(finish_record_review(request.user, batch))
        else:
            interpret_dates(batch.content)
    except AmbiguousDates as ambiguity:
        context.update(date_choice=True, date_form=form, date_examples=ambiguity.examples,
                       batch=batch, row_count=batch.row_count, latest_import=None)
    except CSVValidationError as exc:
        context['wizard_error'] = str(exc)
    return render_wizard(request, context)


def finish_column_mapping(request, batch, table, form, context, aircraft_choice=False, references_first=False):
    try:
        content = normalize_mapping(table, form.cleaned_data['mapping'], form.cleaned_data['time_units'] or 'hours', form.cleaned_data['confirm_short_years'], form.cleaned_data['confirm_overnight'])
        batch.source_metadata = {'excluded_source_lines': batch.source_metadata.get('excluded_source_lines', []), 'references_first': references_first, 'source': table.source_key, 'delimiter': table.delimiter,
            'time_units': form.cleaned_data['time_units'] or 'hours', 'role_times': table.role_times,
            'record_choices': source_record_choices(table, form.cleaned_data['mapping']),
            'block_overnight_confirmed': form.cleaned_data['confirm_overnight'],
            'short_years_confirmed': form.cleaned_data['confirm_short_years'],
            'block_duration_differences_confirmed': form.cleaned_data['confirm_block_difference'],
            'source_errors': table.source_errors, 'notices': table.notices,
            'conversion_notes': [row['label'] + ': ' + row['conversion'] for row in form.rows() if row['conversion']]}
        batch.column_mapping = form.cleaned_data['mapping']
        context.update(resolve_preview(request.user, content, batch=batch))
    except CSVValidationError as exc:
        form.add_error('map_1', str(exc))
        context.update(mapping_context(batch, form))
        context['aircraft_choice'] = aircraft_choice
        context['mapping_choice'] = not aircraft_choice
