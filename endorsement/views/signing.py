"""Endorsement HTTP views: signing."""
from ..participants import issued, can_sign_on_device
from django.utils.http import content_disposition_header
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.http import HttpResponse, JsonResponse, Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods
from django.views.decorators.debug import sensitive_post_parameters
from endorsement.forms import EndorsementForm
from endorsement.documents import RESPONSIBILITY
from endorsement.signing_service import sign_endorsement
from endorsement.endorsement_pdf import endorsement_pdf, endorsement_pdf_filename
from endorsement.catalog import signer_date_applies
from .common import instructor_records_url


@never_cache
@sensitive_post_parameters()
@require_http_methods(['GET', 'POST'])
def sign_invitation(request, token):
    from ..models import EndorsementInvitation
    from ..invitations import token_digest
    invitation = get_object_or_404(EndorsementInvitation.objects.select_related('user'), token_digest=token_digest(token))
    if invitation.account_signing:
        raise Http404('Use your instructor account to sign this endorsement.')
    return _signing_response(request, invitation, token=token)


@login_required
@never_cache
@sensitive_post_parameters()
@require_http_methods(['GET', 'POST'])
def sign_here(request, pk):
    from ..models import EndorsementInvitation
    invitation = get_object_or_404(issued(request.user,EndorsementInvitation.objects.select_related('user')), pk=pk)
    if not can_sign_on_device(request.user,invitation):
        raise Http404('This signing request is not available here.')
    return _signing_response(request, invitation, account_signing=True)


def _signing_response(request, invitation, *, token=None, account_signing=False):
    from ..invitations import invitation_form
    from ..documents import CONSENT, consent_for
    from django.utils import timezone
    from ..encryption import decrypt_payload
    signing_kind = decrypt_payload(invitation.encrypted_data, invitation.user_id)['invitation']['kind']
    is_ground = signing_kind == 'GND'
    account_signing=account_signing or can_sign_on_device(request.user,invitation)
    if request.method=='GET' and request.GET.get('download')=='pdf' and invitation.consumed_at and invitation.endorsement_id:
        if not account_signing and invitation.expires_at<=timezone.now(): raise Http404('This private download link expired.')
        response=HttpResponse(endorsement_pdf(invitation.endorsement),content_type='application/pdf')
        response['Content-Disposition']=content_disposition_header(True,endorsement_pdf_filename(invitation.endorsement))
        response['Cache-Control']='no-store'
        response['X-Robots-Tag']='noindex, nofollow, noarchive'
        return response
    response_context = {'is_ground':is_ground, 'account_signing':account_signing, 'consent_text': CONSENT, 'responsibility': RESPONSIBILITY,
                        'page_title': 'Instructor Signature', 'title': 'D-> | Instructor Signature'}
    if invitation.consumed_at:
        response_context['finished'] = True
        response_context['is_lesson'] = invitation.endorsement.kind in ('LES', 'GND') if invitation.endorsement_id else False
        response_context['invalidation'] = getattr(invitation.endorsement, 'invalidation', None) if invitation.endorsement_id else None
    elif invitation.revoked_at or invitation.expires_at <= timezone.now():
        raise Http404('This signing invitation is no longer available.')
    else:
        from ..instructor_details import pending, details_form, complete_details, SIGNER_FIELDS
        if pending(invitation):
            values = {key:request.POST.get(key, '') for key in SIGNER_FIELDS} if request.method == 'POST' else None
            credentials = details_form(invitation, values, actor=request.user)
            if request.method == 'POST':
                try:
                    complete_details(invitation, values)
                    return redirect(request.path)
                except ValidationError as error:
                    response_context['error'] = 'Complete the instructor details before reviewing your signature.'
                    if not credentials.is_bound or credentials.is_valid():
                        credentials.add_error(None, error.messages[0])
            response_context.update(needs_instructor_details=True, instructor_details_form=credentials,
                instructor_detail_fields=[credentials[key] for key in SIGNER_FIELDS if key in credentials.fields])
            response = render(request, 'endorsement/instructor_sign.html', response_context)
            response['Cache-Control'] = 'no-store'
            response['Referrer-Policy'] = 'same-origin'
            response['X-Robots-Tag'] = 'noindex, nofollow, noarchive'
            return response
        review = invitation_form(invitation, details_only=True)
        if not review.is_valid():
            response_context['unavailable'] = True
        else:
            from ..catalog import short_label, faa_designator, signer_date_applies
            response_context.update(endorsement_title=invitation.endorsement_title, endorsement_designator=faa_designator(review.cleaned_data['kind']), consent_text=consent_for(review), show_signer_date=signer_date_applies(review.document()), document=review.document(), body=review.cleaned_data['expected_body'],
                flight=review.selected_flight, correction_reason=review.cleaned_data.get('correction_reason'))
            response_context['signature_form'] = EndorsementForm()
            if request.method == 'POST':
                response_context['verification_id'] = request.POST.get('verification_id', '')
                form = invitation_form(invitation, request.POST)
                response_context['signature_form'] = form
                if form.is_valid():
                    try:
                        sign_endorsement(invitation.user, None, form, invitation=invitation, signing_actor=request.user if account_signing else None)
                        response_context['finished'] = True
                    except ValidationError as error:
                        response_context['error'] = error.messages[0]
                else:
                    response_context['error'] = 'Draw your signature and confirm before signing.'
    wants_json = 'application/json' in request.headers.get('Accept', '')
    signed_destination = instructor_records_url('ground' if is_ground else 'lessons' if signing_kind == 'LES' else 'endorsements')
    if wants_json:
        response = JsonResponse({'signed':bool(response_context.get('finished')),
            'redirect_url':signed_destination if response_context.get('finished') and account_signing else None,
            'error':response_context.get('error') or ('Invitation needs review. Ask the pilot for a new invitation.' if response_context.get('unavailable') else '')},
            status=422 if request.method == 'POST' and not response_context.get('finished') else 200)
    elif request.method == 'POST' and response_context.get('finished'):
        # A refresh must repeat a GET, never the signature POST.
        response = redirect(signed_destination) if account_signing else redirect('endorsement_sign_invitation', token=token)
    else:
        response = render(request, 'endorsement/instructor_sign.html', response_context)
    # Keep same-origin form provenance for CSRF, while withholding private
    # invitation paths from cross-origin resources and links.
    response['Referrer-Policy'] = 'same-origin'
    response['X-Robots-Tag'] = 'noindex, nofollow, noarchive'
    return response

