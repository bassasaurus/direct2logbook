import logging
import uuid
import math
from datetime import timedelta
from django.contrib.auth import get_user_model
from django.db import transaction

from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.http import require_POST, require_GET
from django.shortcuts import get_object_or_404
from django.urls import reverse
from django.utils import timezone
from .models import PDFRequest, LogbookMarkerPreferences
from .forms import PDFExportForm
from kombu.exceptions import OperationalError

from .pdf_generate_task import pdf_generate


logger = logging.getLogger('django.pdf_output')


@login_required
@require_POST
@csrf_protect
def PDFView(request, user_id):
    sections = None
    layout = 'standard'
    markers = {}
    remember_markers = False
    if 'sections_present' in request.POST or 'sections' in request.POST or 'layout' in request.POST or 'markers' in request.POST:
        data = request.POST.copy()
        if 'layout' in data and 'sections_present' not in data and 'sections' not in data:
            from .sections import DEFAULT_SECTIONS
            data.setlist('sections', DEFAULT_SECTIONS)
        form = PDFExportForm(data, user=request.user)
        if not form.is_valid():
            return JsonResponse({'message': ' '.join(message for errors in form.errors.values() for message in errors), 'errors': form.errors.get_json_data()}, status=400)
        sections = form.cleaned_data['sections']
        layout = form.cleaned_data['layout']
        markers = form.cleaned_data['markers']
        remember_markers = form.cleaned_data['remember_markers']
    # The URL and request body must never choose another user's export.
    # Lock a stable per-account row: even concurrent first requests share a budget.
    with transaction.atomic():
        get_user_model().objects.select_for_update().get(pk=request.user.pk)
        existing = PDFRequest.objects.filter(user=request.user).exclude(
            status__in=[PDFRequest.Status.SENT, PDFRequest.Status.FAILED]).first()
        if existing:
            return JsonResponse({
                'status': existing.status,
                'status_url': reverse('pdf_status', args=[existing.pk]),
                'message': 'A logbook request is already pending. Check its status before requesting another copy.',
            }, status=409 if existing.status == PDFRequest.Status.UNCERTAIN else 202)
        latest = PDFRequest.objects.filter(user=request.user).first()
        if latest:
            wait = math.ceil((latest.created_at + timedelta(minutes=5) - timezone.now()).total_seconds())
            if wait > 0:
                response = JsonResponse({'message': 'Please wait before requesting another logbook copy.'}, status=429)
                response['Retry-After'] = str(wait)
                return response
        job = PDFRequest.objects.create(user=request.user, task_id=str(uuid.uuid4()), sections=sections, layout=layout, markers=markers)
        if remember_markers:
            LogbookMarkerPreferences.objects.update_or_create(user=request.user, defaults={'config': markers})
    status_url = reverse('pdf_status', args=[job.pk])
    try:
        pdf_generate.apply_async(
            args=(request.user.pk,), kwargs={'request_id': str(job.pk)},
            task_id=job.task_id, retry=False,
        )
    except OperationalError:
        logger.exception('Could not confirm PDF task submission for user_id=%s', request.user.pk)
        PDFRequest.objects.filter(pk=job.pk, status=PDFRequest.Status.QUEUED).update(
            status=PDFRequest.Status.UNCONFIRMED, updated_at=timezone.now(),
        )
        return JsonResponse({
            'status_url': status_url,
            'status': 'unconfirmed',
            'message': (
                'We could not confirm your Lobook request. It may still have been queued. '
                'Please check your email before requesting another copy.'
            ),
        }, status=503)

    return JsonResponse({
        'status': 'queued',
        'task_id': job.task_id,
        'status_url': status_url,
        'email': request.user.email,
    }, status=202)


@login_required
@require_GET
def pdf_status(request, request_id):
    job = get_object_or_404(PDFRequest, pk=request_id, user=request.user)
    messages = {
        'queued': f'Lobook request received. We will email it to {request.user.email} when ready.',
        'unconfirmed': 'Queue submission could not be confirmed. Check here and your email before requesting another copy.',
        'retrying': 'A temporary problem interrupted generation. We will retry your Lobook automatically.',
        'processing': 'Your Lobook is being generated.',
        'sending': 'Emailing your Lobook…',
        'sent': 'Check your email',
        'failed': 'Your Lobook could not be generated or submitted. The print button will return shortly so you can try again, or contact support.',
        'delivery_uncertain': 'We could not confirm email delivery. Check your inbox and spam folder before requesting another copy.',
    }
    status = job.status
    if (timezone.now() - job.updated_at).total_seconds() > 900:
        if status == PDFRequest.Status.SENDING:
            status = PDFRequest.Status.UNCERTAIN
        elif status in (PDFRequest.Status.QUEUED, PDFRequest.Status.PROCESSING, PDFRequest.Status.RETRYING):
            status = 'delayed'
            messages[status] = 'Your Logbook request is taking longer than expected. Contact support before requesting another copy.'
    payload = {'status': status, 'message': messages[status]}
    if status == PDFRequest.Status.SENT:
        age_ms = (timezone.now() - job.updated_at).total_seconds() * 1000
        payload['hide_after_ms'] = max(0, min(30000, int(30000 - age_ms)))
    response = JsonResponse(payload)
    response['Cache-Control'] = 'no-store'
    return response


@login_required
@require_GET
def marker_choices(request):
    from django.db.models import Q
    from flights.models import Flight, Aircraft
    term = request.GET.get('q', '').strip()[:70]
    day = None
    if request.GET.get('date'):
        from logbook.date_formats import parse_date as parse_marker_date
        try:
            day = parse_marker_date(request.GET['date'][:70])
        except ValueError:
            return JsonResponse({'message': 'Choose a valid flight date.'}, status=400)
    flights = Flight.objects.filter(user=request.user).exclude(simulator=True).select_related('aircraft_type')
    if day:
        flights = flights.filter(date=day)
    elif term:
        criteria = Q(route__icontains=term) | Q(aircraft_type__aircraft_type__icontains=term)
        if term.isdigit() and int(term) <= 9223372036854775807:
            criteria |= Q(logbook_number=int(term))
        from django.utils.dateparse import parse_date
        try:
            query_day = parse_date(term)
        except ValueError:
            query_day = None
        if query_day:
            criteria |= Q(date=query_day)
        flights = flights.filter(criteria)
    saved = LogbookMarkerPreferences.objects.filter(user=request.user).values_list('config', flat=True).first() or {}
    saved_ids = [item.get('flight_id') for item in [*saved.get('checkrides', []), *saved.get('certificates', [])] if isinstance(item, dict)]
    saved_flights = Flight.objects.filter(user=request.user, pk__in=saved_ids).exclude(simulator=True).select_related('aircraft_type')
    if day or term:
        saved_flights = saved_flights.none()
    matching = flights.order_by('-date', '-logbook_number')
    if not day:
        matching = matching[:50]
    options = {row.pk: row for row in [*matching, *saved_flights]}
    response = JsonResponse({'aircraft': list(Aircraft.objects.filter(user=request.user).order_by('aircraft_type').values('id','aircraft_type')),
        'flights': [{'id': row.pk, 'date': row.date.isoformat(), 'label': f'{row.logbook_number} · {row.date:%m-%d-%Y} · {row.aircraft_type} · {row.route}'}
                    for row in options.values()], 'preferences': saved})
    response['Cache-Control'] = 'no-store'
    return response


@login_required
@require_POST
@csrf_protect
def marker_preview(request):
    from django.core.exceptions import ValidationError
    from .markers import resolve_markers
    form = PDFExportForm(request.POST, user=request.user)
    if not form.is_valid():
        return JsonResponse({'message': ' '.join(message for errors in form.errors.values() for message in errors)}, status=400)
    try:
        plan = resolve_markers(request.user, form.cleaned_data['markers'], validated=True)
    except ValidationError as error:
        return JsonResponse({'message': ' '.join(error.messages)}, status=400)
    response = JsonResponse({'entries': list(plan.entries), 'warnings': list(plan.warnings)})
    response['Cache-Control'] = 'no-store'
    return response
