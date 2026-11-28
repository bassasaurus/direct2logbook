from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST
from flights.models import Flight
from signature.models import Endorsement
from signature.endorsements import EndorsementForm, RESPONSIBILITY, sign_endorsement
from signature.endorsement_pdf import endorsement_pdf
from signature.tasks import queue_endorsement_delivery


@login_required
@never_cache
def create_endorsement(request, flight_id):
    flight = get_object_or_404(Flight.objects.select_related('aircraft_type', 'user'), pk=flight_id, user=request.user)
    form = EndorsementForm(request.POST or None, flight=flight)
    if request.method == 'POST' and form.is_valid():
        try:
            saved = sign_endorsement(request.user, flight, form)
            return redirect('endorsement_detail', pk=saved.pk)
        except ValidationError as error:
            form.add_error(None, error)
    return render(request, 'signature/endorsement_form.html', {'form': form, 'flight': flight, 'responsibility': RESPONSIBILITY,
        'completed_iso': flight.date.isoformat(), 'platform': flight.device_type if flight.simulator else 'aircraft',
        'page_title': 'Add Endorsement', 'title': 'D-> | Add Endorsement', 'parent_link': flight.get_absolute_url(), 'parent_name': 'Flight'})


@login_required
@never_cache
def endorsement_detail(request, pk):
    endorsement = get_object_or_404(Endorsement, pk=pk, user=request.user)
    from signature.rendering import render_signature
    data = endorsement.signed_data
    from django.utils.dateparse import parse_datetime
    return render(request, 'signature/endorsement_detail.html', {'endorsement': endorsement, 'signed': data,
        'signed_at': parse_datetime(data['signed_at']), 'signature_image': render_signature(data['strokes'], data['aspect_ratio']), 'responsibility': RESPONSIBILITY,
        'page_title': 'Endorsement', 'title': 'D-> | Endorsement'})


@login_required
@never_cache
def download_endorsement(request, pk):
    endorsement = get_object_or_404(Endorsement, pk=pk, user=request.user)
    response = HttpResponse(endorsement_pdf(endorsement), content_type='application/pdf')
    response['Content-Disposition'] = f'attachment; filename="endorsement-{endorsement.pk}.pdf"'
    response['Cache-Control'] = 'no-store'
    return response


@login_required
@require_POST
def resend_endorsement(request, pk):
    endorsement = get_object_or_404(Endorsement, pk=pk, user=request.user)
    # Retry pending recipients only; successfully accepted copies are not resent.
    queue_endorsement_delivery(endorsement.pk)
    messages.success(request, 'Pending endorsement copies queued for delivery.')
    return redirect('endorsement_detail', pk=pk)
