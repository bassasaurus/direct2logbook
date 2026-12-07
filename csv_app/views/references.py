"""Aircraft lookup and aircraft/registration resolution endpoints."""
from django.shortcuts import render, redirect, get_object_or_404
from django.http import JsonResponse, Http404
from ..models import CSVImportBatch
from django.contrib.auth.decorators import login_required
from django.views.decorators.http import require_http_methods
from django.db import transaction
from django.views.decorators.csrf import csrf_protect
from ..validation import parse_csv, CSVValidationError
from ..forms import ColumnMappingForm, RecordResolutionForm
from ..records import RecordResolution, validate_record_snapshot, RecordReviewRequired, reopen_record_review
from flights.forms import AircraftForm, TailNumberForm
from django.db import DatabaseError
from logbook.db_errors import database_feedback
from ..mapping import read_source
from .guards import preview_guard, records_guard
from .mapping import finish_column_mapping
from .presentation import inspect_context, mapping_context, records_context, review_context, render_wizard
from .workflow import finish_record_review


@login_required
@csrf_protect
@require_http_methods(['GET', 'POST'])
@transaction.atomic
def csv_records_view(request, batch_id):
    batch = get_object_or_404(CSVImportBatch.objects.select_for_update(), pk=batch_id, user=request.user)
    blocked = records_guard(request, batch)
    if blocked is not None:
        return blocked
    context = inspect_context(request)
    try:
        if batch.records_complete:
            validate_record_snapshot(batch, request.user)
            _, preview = parse_csv(batch.content)
            context.update(review_context(batch, preview))
        else:
            resolution = RecordResolution(request.user, batch.content, batch.record_resolution,
                reference_only=batch.source_metadata.get('reference_stage', False))
            form = RecordResolutionForm(request.POST if request.method == 'POST' else None,
                                        user=request.user, resolution=resolution)
            if request.method == 'POST' and form.is_valid():
                try:
                    with transaction.atomic():
                        choices = form.cleaned_data['resolution']
                        for entry, tail_form in form.pending_tail_forms:
                            tail = tail_form.save(commit=False)
                            tail.user = request.user
                            tail.save()
                            choices['pairs'][entry['key']] = {'aircraft': tail.aircraft_id, 'tailnumber': tail.pk}
                        batch.record_resolution = choices
                        batch.save(update_fields=['record_resolution'])
                except DatabaseError:
                    form.add_error(None, 'A record changed while saving. Reload this step to check the aircraft and tailnumbers.')
                    context.update(records_context(batch, form))
                else:
                    context.update(finish_record_review(request.user, batch))
            elif resolution.issues:
                context.update(records_context(batch, form))
            else:
                context.update(finish_record_review(request.user, batch))
    except RecordReviewRequired:
        batch = reopen_record_review(request.user, batch.pk)
        resolution = RecordResolution(request.user, batch.content, batch.record_resolution,
                reference_only=batch.source_metadata.get('reference_stage', False))
        context.update(records_context(batch, RecordResolutionForm(user=request.user, resolution=resolution)))
    except CSVValidationError as exc:
        context['wizard_error'] = str(exc)
    return render_wizard(request, context)


@login_required
@csrf_protect
@require_http_methods(['GET', 'POST'])
@transaction.atomic
def csv_create_record_view(request, batch_id, kind, index):
    batch = get_object_or_404(CSVImportBatch.objects.select_for_update(), pk=batch_id, user=request.user)
    blocked = records_guard(request, batch)
    if blocked is not None:
        return blocked
    if batch.records_complete:
        return redirect('csv_records', batch_id=batch.pk)
    resolution = RecordResolution(request.user, batch.content, batch.record_resolution,
                reference_only=batch.source_metadata.get('reference_stage', False))
    if kind not in ('aircraft', 'tailnumber'):
        raise Http404
    if kind == 'tailnumber' and resolution.missing_aircraft:
        return redirect('csv_records', batch_id=batch.pk)
    entries = resolution.sources if kind == 'aircraft' else resolution.pairs
    if index >= len(entries):
        raise Http404
    entry = entries[index]
    form_class = AircraftForm if kind == 'aircraft' else TailNumberForm
    initial = {'aircraft_type': entry['source']} if kind == 'aircraft' else {
        'registration': entry['source'], 'aircraft': entry['aircraft']}
    form = form_class(request.POST if request.method == 'POST' else None, user=request.user, initial=initial)
    if request.method == 'POST' and form.is_valid():
        try:
            with transaction.atomic():
                item = form.save(commit=False)
                item.user = request.user
                item.save()
                choices = batch.record_resolution.copy()
                if kind == 'aircraft':
                    choices.setdefault('aircraft', {})[entry['key']] = item.pk
                else:
                    choices.setdefault('pairs', {})[entry['key']] = {
                        'aircraft': item.aircraft_id, 'tailnumber': item.pk}
                batch.record_resolution = choices
                batch.save(update_fields=['record_resolution'])
        except DatabaseError as exc:
            errors, _ = database_feedback(exc, kind)
            for field, messages in errors.items():
                for message in messages:
                    form.add_error(field if field in form.fields else None, message)
        else:
            return redirect('csv_records', batch_id=batch.pk)
    context = inspect_context(request)
    context.update(form=form, batch=batch, record_kind=kind,
                   record_title='New Aircraft' if kind == 'aircraft' else 'New Tailnumber')
    return render(request, 'csv_app/create_record.html', context)


@login_required
@csrf_protect
@require_http_methods(['GET', 'POST'])
@transaction.atomic
def csv_aircraft_lookup_view(request, batch_id):
    batch = get_object_or_404(CSVImportBatch.objects.select_for_update(), pk=batch_id, user=request.user)
    context = inspect_context(request)
    blocked = preview_guard(request, batch, context=context)
    if blocked is not None:
        return blocked
    if batch.mapping_complete:
        return redirect('csv_date_order', batch_id=batch.pk)
    saved = batch.column_mapping.get('_pending_columns')
    if not saved:
        return redirect('csv_mapping', batch_id=batch.pk)
    table = read_source(batch.content, user=request.user)
    data = dict(saved)
    data['map_1'] = 'registry'
    if request.method == 'POST':
        data.update({name: value for name, value in request.POST.items() if name.startswith('registry_')})
    form = ColumnMappingForm(data if request.method == 'POST' else None, table=table, initial=data,
        registry_saved=batch.column_mapping.get('_registry_progress'), excluded_lines=batch.source_metadata.get('excluded_source_lines', []))
    if request.method == 'POST' and request.POST.get('validate_only') == '1':
        return JsonResponse({'valid': form.is_valid(), 'errors': form.errors.get_json_data()})
    if request.method == 'POST' and form.is_valid():
        aircraft_mapping = form.cleaned_data['mapping'].get('aircraft', {})
        if aircraft_mapping.get('pending_registry'):
            batch.column_mapping['_registry_progress'] = aircraft_mapping
            batch.save(update_fields=['column_mapping'])
            return redirect('csv_aircraft_lookup', batch_id=batch.pk)
        finish_column_mapping(request, batch, table, form, context, aircraft_choice=True, references_first=True)
    else:
        context.update(mapping_context(batch, form))
        context.update(aircraft_choice=True, mapping_choice=False)
    return render_wizard(request, context)
