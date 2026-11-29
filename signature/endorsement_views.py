from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.http import HttpResponse, JsonResponse, Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST, require_http_methods
from django.views.decorators.debug import sensitive_post_parameters
from flights.models import Flight
from signature.models import Endorsement
from signature.endorsements import EndorsementForm, RESPONSIBILITY, sign_endorsement, capture_request_digest
from signature.endorsement_pdf import endorsement_pdf
from signature.catalog import signer_date_applies
from signature.tasks import queue_endorsement_delivery


@login_required
@never_cache
def endorsement_list(request):
    from django.core.paginator import Paginator
    owned = Endorsement.objects.filter(user=request.user).exclude(kind='LES').select_related('flight', 'replacement').order_by('-completed_date', '-pk')
    page = Paginator(owned, 50).get_page(request.GET.get('page'))
    rows = []
    for item in page:
        signed = item.signed_data
        document = signed['document']
        rows.append({'endorsement': item, 'document': document, 'flight_reference': signed.get('flight_reference') or item.flight_index})
    from .catalog import catalog_groups
    on_training = request.resolver_match.url_name == 'training'
    from .models import EndorsementInvitation
    from django.utils import timezone
    pending = EndorsementInvitation.objects.filter(user=request.user, consumed_at__isnull=True, revoked_at__isnull=True, expires_at__gt=timezone.now()).order_by('-created_at')
    from .encryption import decrypt_payload
    pending = [item for item in pending if decrypt_payload(item.encrypted_data, request.user.pk)['invitation']['kind'] != 'LES']
    return render(request, 'signature/endorsement_list.html', {
        'catalog_groups':catalog_groups('training') if on_training else [],
        'pending_invitations': pending,
        'endorsements': rows, 'page_obj': page, 'is_paginated': page.has_other_pages(),
        'page_title': 'Training' if on_training else 'Endorsements', 'title': 'D-> | Training',
        'home_link': None if on_training else reverse('home'),
        'parent_link': reverse('home') if on_training else reverse('training'),
        'parent_name': 'Home' if on_training else 'Training'})


@login_required
@never_cache
def create_endorsement(request, flight_id=None, corrects_id=None):
    flight = get_object_or_404(Flight.objects.select_related('aircraft_type', 'user'), pk=flight_id, user=request.user) if flight_id else None
    from .catalog import CATALOG
    initial = {'kind': request.GET['kind']} if request.GET.get('kind') in CATALOG else {}
    original = get_object_or_404(Endorsement, pk=corrects_id, user=request.user) if corrects_id else None
    from .catalog import available_for_new
    selected_kind = request.POST.get('kind') or request.GET.get('kind')
    if not original and selected_kind in CATALOG and not available_for_new(selected_kind):
        raise Http404('This endorsement is available only in historical records.')
    if original:
        if Endorsement.objects.filter(supersedes=original).exists():
            return redirect('endorsement_detail', pk=original.replacement.pk)
        document = original.signed_data['document']
        initial.update({key: value for key, value in document.items() if key in EndorsementForm.base_fields})
        initial.update(document.get('details', {}))
        initial.update(supersedes=original.pk, flight_index=original.flight_id)
    if original and original.flight_id:
        flight = original.flight
    origin = ('flight' if flight else 'training') if not original else None
    form = EndorsementForm(request.POST or None, flight=flight, user=request.user, initial=initial, details_only=True, origin=origin)
    from .catalog_api import catalog_response
    catalog = catalog_response(request.user, flight if not original else None, include_kind=original.kind if original else None)
    if original and original.kind == 'LES':
        catalog = catalog_response(request.user, flight)
    from django import forms
    form.fields['kind'].widget = forms.HiddenInput()
    endorsement_title = next((row['label'] for row in catalog['catalog'] if row['kind']==form['kind'].value()), 'Endorsement')
    from .catalog import catalog_groups
    groups = catalog_groups('training' if original and original.kind != 'LES' else 'flight' if flight else 'training')
    if request.method == 'POST':
        # A lost-response retry must still open the original signed copy, even
        # if its optional linked flight has since changed or been removed.
        try:
            submission = form.fields['submission_id'].clean(request.POST.get('submission_id'))
            previous = Endorsement.objects.filter(user=request.user, submission_id=submission).first()
            if previous:
                if previous.request_fingerprint != capture_request_digest(request.POST, flight_id):
                    raise ValidationError('This signing request was already used for different details. Review and sign again.')
                return redirect('endorsement_detail', pk=previous.pk)
            if form.is_valid():
                from .invitations import send_invitation
                send_invitation(request.user, form, request.build_absolute_uri)
                messages.success(request, 'Signing invitation emailed to the instructor. No endorsement is signed yet.')
                return redirect('flight_detail', pk=flight.pk) if flight else redirect('training')
        except ValidationError as error:
            form.add_error(None, error)
        except Exception:
            form.add_error(None, 'Invitation could not be emailed. Your details are still here; try again.')
    from .draft_preview import draft_preview
    draft = draft_preview(form)
    return render(request, 'signature/endorsement_form.html', {'draft_preview':draft, 'form': form, 'flight': flight, 'responsibility': RESPONSIBILITY,
        'catalog': catalog, 'endorsement_title':endorsement_title, 'endorsement_designator':next((row['faa_designator'] for row in catalog['catalog'] if row['kind']==form['kind'].value()), ''), 'catalog_groups':groups, 'correcting': original, 'page_title':endorsement_title, 'title':'D-> | '+endorsement_title,
        'home_link': reverse('home'), 'parent_link': reverse('flight_detail',args=[flight.pk]) if flight else reverse('training'), 'parent_name': 'Flight Detail' if flight else 'Training'})


@login_required
@never_cache
def endorsement_detail(request, pk):
    endorsement = get_object_or_404(Endorsement, pk=pk, user=request.user)
    from signature.rendering import render_signature
    data = endorsement.signed_data
    from django.utils.dateparse import parse_datetime
    return render(request, 'signature/endorsement_detail.html', {'endorsement': endorsement, 'signed': data,
        'show_signer_date':signer_date_applies(data['document']), 'signed_at': parse_datetime(data['signed_at']), 'signature_image': render_signature(data['strokes'], data['aspect_ratio']), 'responsibility': RESPONSIBILITY,
        'page_title': 'Endorsement', 'title': 'D-> | Endorsement',
        'home_link': reverse('home'), 'parent_link': reverse('training'), 'parent_name': 'Training'})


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


@login_required
@never_cache
def endorsement_audit(request, pk):
    item = get_object_or_404(Endorsement, pk=pk, user=request.user)
    data = item.signed_data
    invalidation = getattr(item, 'invalidation', None)
    response = JsonResponse({'endorsement_id': item.pk, 'fingerprint': item.fingerprint,
        'invalidation': {'reason':invalidation.reason, 'actor_id':invalidation.actor_id, 'created_at':invalidation.created_at} if invalidation else None,
        'audit': data.get('signing_audit'), 'legacy_unverified': 'signing_audit' not in data,
        'supersedes_id': item.supersedes_id,
        'replaced_by_id': Endorsement.objects.filter(supersedes=item).values_list('pk', flat=True).first()})
    response['Content-Disposition'] = f'attachment; filename="endorsement-{pk}-audit.json"'
    return response


@login_required
@never_cache
@require_http_methods(['GET', 'POST'])
def invalidate_endorsement(request, pk):
    from django import forms
    from django.contrib.auth import get_user_model
    from django.db import transaction
    from .models import EndorsementInvalidation
    from .endorsements import reset_corrected_reminder
    class InvalidationForm(forms.Form):
        reason = forms.CharField(max_length=2000, label='Reason', widget=forms.Textarea(attrs={'class':'form-control', 'rows':3, 'required':True}))
    item = get_object_or_404(Endorsement, pk=pk, user=request.user)
    if hasattr(item, 'invalidation'):
        return redirect('endorsement_detail', pk=pk)
    form = InvalidationForm(request.POST if request.method == 'POST' else None)
    if request.method == 'POST' and form.is_valid():
        with transaction.atomic():
            get_user_model().objects.select_for_update().get(pk=request.user.pk)
            item = get_object_or_404(Endorsement, pk=pk, user=request.user)
            _, created = EndorsementInvalidation.objects.get_or_create(endorsement=item,
                defaults={'actor_id':request.user.pk, 'reason':form.cleaned_data['reason']})
            if created:
                reset_corrected_reminder(request.user, item)
        messages.success(request, 'Endorsement invalidated. The original signed record and audit trail are preserved.')
        return redirect('endorsement_detail', pk=pk)
    return render(request, 'signature/endorsement_invalidate.html', {'form':form, 'endorsement':item,
        'page_title':'Invalidate Endorsement', 'parent_link':reverse('endorsement_detail', args=[pk]), 'parent_name':'Endorsement',
        'home_link':reverse('home')})


@login_required
@require_POST
def revoke_invitation(request, pk):
    from .models import EndorsementInvitation
    from django.utils import timezone
    EndorsementInvitation.objects.filter(pk=pk, user=request.user, consumed_at__isnull=True).update(revoked_at=timezone.now())
    messages.success(request, 'Signing invitation cancelled.')
    return redirect('training')


@never_cache
@sensitive_post_parameters()
@require_http_methods(['GET', 'POST'])
def sign_invitation(request, token):
    from .models import EndorsementInvitation
    from .invitations import token_digest, invitation_form
    from .verification import send_challenge
    from .endorsements import CONSENT, consent_for
    from django.utils import timezone
    invitation = get_object_or_404(EndorsementInvitation.objects.select_related('user'), token_digest=token_digest(token))
    response_context = {'consent_text': CONSENT, 'responsibility': RESPONSIBILITY,
                        'page_title': 'Instructor Signature', 'title': 'D-> | Instructor Signature'}
    if invitation.consumed_at:
        response_context['finished'] = True
        response_context['invalidation'] = getattr(invitation.endorsement, 'invalidation', None) if invitation.endorsement_id else None
    elif invitation.revoked_at or invitation.expires_at <= timezone.now():
        raise Http404('This signing invitation is no longer available.')
    else:
        review = invitation_form(invitation, details_only=True)
        if not review.is_valid():
            response_context['unavailable'] = True
        else:
            from .catalog import short_label, faa_designator, signer_date_applies
            response_context.update(endorsement_title=short_label(review.cleaned_data['kind']), endorsement_designator=faa_designator(review.cleaned_data['kind']), consent_text=consent_for(review), show_signer_date=signer_date_applies(review.document()), document=review.document(), body=review.cleaned_data['expected_body'],
                flight=review.selected_flight, correction_reason=review.cleaned_data.get('correction_reason'))
            response_context['signature_form'] = EndorsementForm()
            if request.method == 'POST':
                response_context['verification_id'] = request.POST.get('verification_id', '')
                form = invitation_form(invitation, request.POST)
                response_context['signature_form'] = form
                if form.is_valid():
                    try:
                        sign_endorsement(invitation.user, None, form, invitation=invitation)
                        response_context['finished'] = True
                    except ValidationError as error:
                        response_context['error'] = error.messages[0]
                else:
                    response_context['error'] = 'Draw your signature and confirm before signing.'
    wants_json = 'application/json' in request.headers.get('Accept', '')
    if wants_json:
        response = JsonResponse({'signed':bool(response_context.get('finished')),
            'error':response_context.get('error') or ('Invitation needs review. Ask the pilot for a new invitation.' if response_context.get('unavailable') else '')},
            status=422 if request.method == 'POST' and not response_context.get('finished') else 200)
    elif request.method == 'POST' and response_context.get('finished'):
        # A refresh must repeat a GET, never the signature POST.
        response = redirect('endorsement_sign_invitation', token=token)
    else:
        response = render(request, 'signature/instructor_sign.html', response_context)
    # Keep same-origin form provenance for CSRF, while withholding private
    # invitation paths from cross-origin resources and links.
    response['Referrer-Policy'] = 'same-origin'
    response['X-Robots-Tag'] = 'noindex, nofollow, noarchive'
    return response


@login_required
@never_cache
@require_POST
def preview_endorsement(request):
    from .catalog_api import preview_response
    import json
    try:
        data = json.loads(request.body)
    except (ValueError, TypeError):
        return JsonResponse({'detail':'Supply endorsement details.'}, status=400)
    if not isinstance(data, dict):
        return JsonResponse({'detail':'Supply endorsement details.'}, status=400)
    flight = get_object_or_404(Flight, pk=data['origin_flight_id'], user=request.user) if data.get('origin_flight_id') else None
    result, _ = preview_response(request.user, data, flight)
    return JsonResponse(result)


@login_required
@require_POST
def resend_signing_invitation(request,pk):
    from .models import EndorsementInvitation
    from .invitations import resend_invitation
    row=get_object_or_404(EndorsementInvitation,pk=pk,user=request.user)
    try:
        resend_invitation(request.user,row,request.build_absolute_uri)
        messages.success(request,'Invitation resent. Use the newest email link.')
    except ValidationError as error:
        messages.error(request,error.messages[0])
    except Exception:
        messages.error(request,'Email could not be sent. Please try again.')
    return redirect('training')


@login_required
@never_cache
@require_http_methods(['GET'])
def invitation_status(request):
    """Account-owned receipts only: never return the bearer link or draft."""
    from .models import EndorsementInvitation
    from django.utils import timezone
    ids = request.GET.getlist('id')
    if len(ids) > 200 or any(not value.isdecimal() or len(value) > 18 for value in ids):
        return JsonResponse({'error': 'Invalid invitation selection.'}, status=400)
    rows = EndorsementInvitation.objects.filter(user=request.user, pk__in=ids).select_related('endorsement').only(
        'pk', 'consumed_at', 'revoked_at', 'expires_at', 'endorsement_id', 'endorsement__user_id')
    updates = []
    for row in rows:
        state = 'pending'
        if row.consumed_at:
            state = 'signed' if row.endorsement_id and row.endorsement.user_id == request.user.pk else 'unavailable'
        elif row.revoked_at:
            state = 'cancelled'
        elif row.expires_at <= timezone.now():
            state = 'expired'
        item = {'id': row.pk, 'state': state}
        if state == 'signed':
            item['url'] = reverse('endorsement_detail', args=[row.endorsement_id])
        updates.append(item)
    return JsonResponse({'invitations': updates})
