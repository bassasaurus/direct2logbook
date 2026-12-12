"""Endorsement HTTP views: records."""
from ..participants import accessible
from django.utils.http import content_disposition_header
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import HttpResponse, JsonResponse, Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST, require_http_methods
from endorsement.models import Endorsement
from endorsement.endorsements import RESPONSIBILITY
from endorsement.endorsement_pdf import endorsement_pdf, endorsement_pdf_filename
from endorsement.catalog import signer_date_applies
from endorsement.tasks import queue_endorsement_delivery


@login_required
@never_cache
def endorsement_detail(request, pk):
    endorsement = get_object_or_404(accessible(request.user,Endorsement.objects.all()), pk=pk)
    from endorsement.rendering import render_signature
    data = endorsement.signed_data
    from ..solo_rescission import status
    from ..expiry import signing_zone
    from django.utils.dateparse import parse_datetime
    return render(request, 'endorsement/endorsement_detail.html', {'endorsement': endorsement, 'signed': data,
        'can_manage':endorsement.user_id==request.user.pk, 'endorsement_status':status(endorsement, data), 'expiry_timezone':signing_zone(data),
        'show_signer_date':signer_date_applies(data['document']), 'signed_at': parse_datetime(data['signed_at']), 'signature_image': render_signature(data['strokes'], data['aspect_ratio']), 'responsibility': RESPONSIBILITY,
        'page_title': 'Ground Training' if endorsement.kind == 'GND' else 'Endorsement', 'title': 'D-> | Ground Training' if endorsement.kind == 'GND' else 'D-> | Endorsement',
        'home_link': reverse('home'), 'parent_link': reverse('training'), 'parent_name': 'Training'})


@login_required
@never_cache
def download_endorsement(request, pk):
    endorsement = get_object_or_404(accessible(request.user,Endorsement.objects.all()), pk=pk)
    response = HttpResponse(endorsement_pdf(endorsement), content_type='application/pdf')
    response['Content-Disposition'] = content_disposition_header(True, endorsement_pdf_filename(endorsement))
    response['Cache-Control'] = 'no-store'
    return response


@login_required
@require_POST
def resend_endorsement(request, pk):
    endorsement = get_object_or_404(Endorsement, pk=pk, user=request.user)
    if endorsement.kind in ('LES', 'GND'):
        return redirect('endorsement_detail', pk=pk)
    # Retry pending recipients only; successfully accepted copies are not resent.
    queue_endorsement_delivery(endorsement.pk)
    messages.success(request, 'Pending endorsement copies queued for delivery.')
    return redirect('endorsement_detail', pk=pk)


@login_required
@never_cache
def endorsement_audit(request, pk):
    item = get_object_or_404(accessible(request.user,Endorsement.objects.all()), pk=pk)
    data = item.signed_data
    invalidation = getattr(item, 'invalidation', None)
    response = JsonResponse({'endorsement_id': item.pk, 'fingerprint': item.fingerprint,
        'invalidation': {'reason':invalidation.reason, 'source':invalidation.source, 'actor_id':invalidation.actor_id, 'created_at':invalidation.created_at} if invalidation else None,
        'audit': data.get('signing_audit'), 'legacy_unverified': 'signing_audit' not in data,
        'supersedes_id': item.supersedes_id,
        'replaced_by_id': Endorsement.objects.filter(supersedes=item).values_list('pk', flat=True).first()})
    response['Content-Disposition'] = f'attachment; filename="endorsement-{pk}-audit.json"'
    return response


@login_required
@never_cache
@require_http_methods(['GET'])
def endorsement_status(request):
    """Account-owned lifecycle states, without decrypting signed documents."""
    from django.utils import timezone
    ids = request.GET.getlist('id')
    if len(ids) > 100 or any(not value.isdecimal() or len(value) > 18 for value in ids):
        return JsonResponse({'error':'Invalid endorsement selection.'}, status=400)
    rows = accessible(request.user,Endorsement.objects.filter(pk__in=ids)).select_related('invalidation','lifecycle')
    now = timezone.now()
    results = []
    for row in rows:
        event = getattr(row, 'invalidation', None)
        lifecycle = getattr(row, 'lifecycle', None)
        state = 'previous' if row.kind in ('LES', 'GND') and event else 'rescinded' if event and event.source == 'instructor_void' else 'invalidated' if event else 'expired' if lifecycle and lifecycle.expires_at and lifecycle.expires_at <= now else 'signed'
        results.append({'id':row.pk, 'state':state})
    return JsonResponse({'endorsements':results})


@login_required
@never_cache
@require_http_methods(['GET', 'POST'])
def invalidate_endorsement(request, pk, create_replacement=False, correct_flight=False):
    from django import forms
    from ..custody import invalidate_signed_record
    class InvalidationForm(forms.Form):
        reason = forms.CharField(required=not correct_flight, max_length=500 if create_replacement else 2000, label='Changes (Optional)' if correct_flight else 'Reason',
            widget=forms.Textarea(attrs={'class':'form-control', 'rows':3}))
    item = get_object_or_404(Endorsement, pk=pk, user=request.user)
    if correct_flight and (item.kind != 'LES' or not item.flight_id):
        raise Http404('A linked lesson is required to correct a flight.')
    if correct_flight and Endorsement.objects.filter(supersedes=item).exists():
        return redirect('endorsement_detail', pk=item.replacement.pk)
    flight_correction_url = (reverse('flight_update', args=[item.flight_id]) + f'?lesson_correction={item.pk}') if correct_flight else None
    if item.is_test_endorsement and not create_replacement:
        return redirect('endorsement_correct', corrects_id=pk)
    if hasattr(item, 'invalidation'):
        if correct_flight:
            return redirect(flight_correction_url)
        if create_replacement:
            return redirect('endorsement_correct', corrects_id=pk)
        return redirect('endorsement_detail', pk=pk)
    form = InvalidationForm(request.POST if request.method == 'POST' else None,
        initial={'reason':item.correction_request.reason[:500] if create_replacement else item.correction_request.reason} if hasattr(item,'correction_request') else None)
    if request.method == 'POST' and form.is_valid():
        invalidate_signed_record(request.user, item, form.cleaned_data['reason'] or 'Flight correction: previous lesson version preserved.')
        messages.success(request, 'Previous lesson version saved. You can now correct the flight.' if item.kind == 'LES' else 'Endorsement invalidated. The original signed record is preserved; both signatories will be notified.')
        if correct_flight:
            return redirect(flight_correction_url)
        if create_replacement:
            return redirect('endorsement_correct', corrects_id=pk)
        return redirect('endorsement_detail', pk=pk)
    title = 'Correct / Replace' if item.is_test_endorsement else 'Invalidate and Create Replacement' if create_replacement else 'Invalidate Endorsement'
    if correct_flight:
        title = 'Correct Flight'
    elif create_replacement and item.kind == 'LES':
        title = 'Correct Lesson Details'
    return render(request, 'endorsement/endorsement_invalidate.html', {'form':form, 'endorsement':item, 'correct_flight':correct_flight,
        'create_replacement':create_replacement, 'page_title':title,
        'parent_link':reverse('endorsement_detail', args=[pk]), 'parent_name':'Endorsement', 'home_link':reverse('home')})

